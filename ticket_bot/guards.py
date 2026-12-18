"""Kirish holati va CAPTCHA/noodatiy sahifa nazorati.

Parol HECH QACHON kiritilmaydi, CAPTCHA aylanib o'tilmaydi: foydalanuvchi o'zi hal qiladi,
skript esa kutib turadi.
"""
from __future__ import annotations

import re
import time

from playwright.sync_api import Page

from .browser import SESSION_ORIGIN, ResponseWatcher, save_session, snapshot
from .config import LOGIN_URL, TRAINS_URL
from .logger import log
from .notifier import Notifier

_KIRISH = re.compile(r"^\s*kirish\s*$", re.I)
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")

_CAPTCHA_SELECTORS = (
    "iframe[src*='captcha']:not([src*='size=invisible']), "
    "iframe[title*='captcha' i], iframe[src*='challenges.cloudflare.com'], "
    ".g-recaptcha, .h-captcha, .cf-turnstile, #captcha, [id*='captcha' i]"
)
_CAPTCHA_TEXT = re.compile(
    r"captcha|men robot emasman|я не робот|not a robot|verify you are human|checking your browser|"
    r"just a moment|attention required|access denied|too many requests",
    re.I,
)


def is_auth_url(url: str) -> bool:
    return "/auth/" in url


def in_login_flow(url: str) -> bool:
    """Foydalanuvchi hali kirish jarayonida: sayt login sahifasi YOKI tashqi sahifa (OneID va h.k.).
    Bunday paytda sahifaga tegmaymiz, aks holda OneID formasi har 5 soniyada yangilanib ketadi."""
    if is_auth_url(url):
        return True
    return bool(url) and url != "about:blank" and not url.startswith(SESSION_ORIGIN)


def login_state(page: Page, wait_s: float = 10) -> bool | None:
    """True = kirilgan (o'ng yuqorida ism/akkaunt menyusi), False = "KIRISH" ko'rinadi, None = aniqlanmadi."""
    deadline = time.time() + wait_s
    while True:
        try:
            if page.locator(".account-menu__trigger").filter(visible=True).count() > 0:
                return True
            if page.get_by_text(_EMAIL).filter(visible=True).count() > 0:
                return True
            kirish = (page.locator(".login-link")
                      .or_(page.get_by_role("link", name=_KIRISH))
                      .or_(page.get_by_role("button", name=_KIRISH))).filter(visible=True)
            if kirish.count() > 0:
                return False
        except Exception:
            pass
        if time.time() > deadline:
            return None
        page.wait_for_timeout(500)


def ensure_logged_in(page: Page, notifier: Notifier) -> None:
    """Kirilmagan bo'lsa login sahifasini ochib, foydalanuvchi o'zi kirgunicha kutadi."""
    if is_auth_url(page.url) or "trains-page" not in page.url:
        if not is_auth_url(page.url):
            page.goto(TRAINS_URL, wait_until="domcontentloaded")
    if not is_auth_url(page.url):
        state = login_state(page)
        if state is True:
            log.info("Tizimga kirilgan.")
            save_session(page)
            return
        if state is None:
            log.warning("Kirish holati aniqlanmadi (KIRISH ham, email ham topilmadi) — kirilgan deb davom etaman.")
            snapshot(page, "login_unknown")
            return
        page.goto(LOGIN_URL, wait_until="domcontentloaded")

    msg = "🔐 Tizimga kirilmagan. Ochilgan Chrome oynasida qo'lda kiring — skript kutib turibdi."
    print("\n" + "=" * 70 + f"\n{msg}\n" + "=" * 70 + "\n")
    notifier.send(msg, key="login", min_gap=600)

    while True:
        page.wait_for_timeout(5_000)
        if in_login_flow(page.url):
            continue  # foydalanuvchi hali login sahifasida yoki OneID'da
        # OneID'dan qaytgach sayt tokenni olishi uchun vaqt beramiz (aks holda callback uzilib qoladi)
        try:
            page.wait_for_load_state("networkidle", timeout=10_000)
        except Exception:
            pass
        if in_login_flow(page.url):
            continue
        if "trains-page" not in page.url:
            page.goto(TRAINS_URL, wait_until="domcontentloaded")
        if login_state(page, wait_s=8) is not False:
            log.info("Kirish muvaffaqiyatli, davom etaman.")
            save_session(page)
            notifier.send("✅ Tizimga kirildi, davom etyapman.")
            return
        page.goto(LOGIN_URL, wait_until="domcontentloaded")


def detect_anomaly(page: Page, watcher: ResponseWatcher, expect_path: str | None = None) -> str | None:
    """CAPTCHA, bloklanish yoki kutilmagan sahifa bo'lsa sababini qaytaradi."""
    try:
        if page.locator(_CAPTCHA_SELECTORS).filter(visible=True).count() > 0:
            return "CAPTCHA elementi topildi"
        title = page.title()
        if _CAPTCHA_TEXT.search(title or ""):
            return f"Shubhali sahifa sarlavhasi: {title!r}"
        if page.get_by_text(_CAPTCHA_TEXT).filter(visible=True).count() > 0:
            return "Sahifada CAPTCHA/bloklanish matni bor"
    except Exception as e:
        log.debug("anomaly tekshiruvida xato: %s", e)
    if watcher.blocked_status:
        return f"Sayt HTTP {watcher.blocked_status} qaytardi (bloklanish/limit)"
    if "eticket.uzrailpass.uz" not in page.url:
        return f"Kutilmagan domen: {page.url}"
    if expect_path and expect_path not in page.url and not is_auth_url(page.url):
        return f"Kutilmagan sahifa: {page.url}"
    return None


RATE_LIMIT_BACKOFF = (180, 360, 600)   # ketma-ket 429 larda kutish (soniya)


def is_rate_limit(reason: str | None) -> bool:
    return bool(reason) and reason.startswith("Sayt HTTP 429")


def wait_rate_limited(page: Page, watcher: ResponseWatcher, notifier: Notifier, strike: int) -> None:
    """HTTP 429: hech qanday so'rov yubormay kutamiz, keyin o'zimiz davom etamiz (foydalanuvchi shart emas)."""
    backoff = RATE_LIMIT_BACKOFF[min(strike, len(RATE_LIMIT_BACKOFF)) - 1]
    wait = max(backoff, watcher.retry_after or 0)
    snapshot(page, "rate_limit")
    msg = (f"⏳ Sayt so'rovlar limitini qo'lladi (HTTP 429). {int(wait)} s kutib, "
           f"sekinroq tezlikda o'zim davom etaman.")
    log.warning(msg)
    notifier.send(msg, key="ratelimit", min_gap=600)
    page.wait_for_timeout(wait * 1000)
    watcher.reset()


def wait_until_resolved(page: Page, watcher: ResponseWatcher, notifier: Notifier, reason: str,
                        expect_path: str | None = None) -> None:
    """Telegramga xabar berib, muammo yo'qolguncha kutadi (hech narsa bosmaydi)."""
    snapshot(page, "anomaly")
    msg = (f"⚠️ To'xtadim: {reason}\nBrauzerda muammoni o'zingiz hal qiling "
           f"(CAPTCHA'ni yeching / qidiruv sahifasiga qayting). Hal bo'lgach o'zim davom etaman.")
    print("\n" + "=" * 70 + f"\n{msg}\n" + "=" * 70 + "\n")
    notifier.send(msg, key="anomaly:" + reason[:40], min_gap=300)

    if watcher.blocked_status:
        # Limitga tushgan bo'lsak — biroz dam olamiz
        log.info("Bloklanish belgisi: 120 s kutaman.")
        page.wait_for_timeout(120_000)
        watcher.reset()

    while True:
        page.wait_for_timeout(10_000)
        if is_auth_url(page.url):
            ensure_logged_in(page, notifier)
        r = detect_anomaly(page, watcher, expect_path)
        if r is None:
            log.info("Muammo hal bo'ldi, davom etaman.")
            notifier.send("✅ Muammo hal bo'ldi, kuzatuv davom etmoqda.")
            return
        log.debug("Hali ham: %s", r)
