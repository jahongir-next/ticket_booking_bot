"""Brauzer: alohida profil bilan persistent context, yordamchi funksiyalar."""
from __future__ import annotations

import datetime as dt
import json
import os
import socket
from dataclasses import dataclass, field
from pathlib import Path

from playwright.sync_api import BrowserContext, Page, Playwright, Response
from playwright.sync_api import Error as PWError

from .ext_relay import ExtensionRelay
from .logger import log

SCREENSHOT_DIR = Path(__file__).resolve().parent.parent / "screenshots"
SESSION_ORIGIN = "https://eticket.uzrailpass.uz"
_session_file: Path | None = None
# Ochiq turgan Chrome'ga ulanish manzili (chrome --remote-debugging-port=9222 bilan ishga tushirilgan).
# O'chirish uchun: TICKET_BOT_CDP_URL=off
CDP_URL = os.environ.get("TICKET_BOT_CDP_URL", "http://127.0.0.1:9222")
# Kengaytma (chrome-extension/) ulanishini qancha kutish. O'chirish: TICKET_BOT_EXTENSION=off
USE_EXTENSION = os.environ.get("TICKET_BOT_EXTENSION", "on").lower() not in ("off", "0", "false", "no")
EXT_WAIT_S = 3.0
_attached = False  # True bo'lsa, foydalanuvchining Chrome'iga ulanganmiz: faqat o'z tabimizni yopamiz
# Faqat login kalitlari. Qidiruv holati (foundTrains, trainsList, st-code ...) saqlanmaydi:
# u tiklansa sayt eski qidiruv natijalarini ko'rsatib qo'yadi.
AUTH_KEYS = ("token", "user", "userId", "userIdHc")

# Sayt login tokenini sessionStorage'da saqlaydi (brauzer yopilganda o'chadi).
# Shu sababli uni faylga saqlab, har yangi tabda BIR MARTA (sahifa skriptlaridan oldin) tiklaymiz.
_RESTORE_JS = """
(() => {
  try {
    if (location.origin !== %(origin)s) return;
    if (sessionStorage.getItem('__tb_restored')) return;
    sessionStorage.setItem('__tb_restored', '1');
    const data = %(data)s;
    if (sessionStorage.getItem('token')) return;
    for (const [k, v] of Object.entries(data)) sessionStorage.setItem(k, v);
  } catch (e) {}
})();
"""


@dataclass
class ResponseWatcher:
    """Sahifadagi HTTP javoblarni kuzatadi (429/403 = bloklanish belgisi)."""
    blocked_status: int | None = None
    last_trains_status: int | None = None
    retry_after: float | None = None    # 429 javobidagi Retry-After (soniya), bo'lsa
    _hits: list = field(default_factory=list)

    def __call__(self, resp: Response):
        try:
            if "eticket.uzrailpass.uz" not in resp.url:
                return
            if "/api/v3/handbook/trains/list" in resp.url:
                self.last_trains_status = resp.status
            if resp.status in (403, 429):
                self.blocked_status = resp.status
                log.warning("HTTP %s: %s", resp.status, resp.url)
                try:
                    headers = resp.headers
                except Exception:
                    headers = {}
                rl = {k: v for k, v in headers.items()
                      if k.lower() == "retry-after" or "ratelimit" in k.lower()}
                if rl:
                    log.warning("Limit sarlavhalari: %s", rl)
                ra = headers.get("retry-after")
                if ra and ra.strip().isdigit():
                    self.retry_after = float(ra.strip())
        except Exception:
            pass

    def reset(self):
        self.blocked_status = None
        self.retry_after = None


def _cdp_listening(url: str) -> bool:
    """CDP porti ochiqligini tez tekshiradi (Playwright'ning uzoq timeout'ini kutmaslik uchun)."""
    if url.lower() in ("", "off", "0", "false", "no"):
        return False
    try:
        hostport = url.split("://", 1)[-1].split("/", 1)[0]
        host, _, port = hostport.rpartition(":")
        with socket.create_connection((host or "127.0.0.1", int(port)), timeout=0.5):
            return True
    except (OSError, ValueError):
        return False


def _attach_extension(pw: Playwright) -> tuple[BrowserContext, Page] | None:
    """Asosiy Chrome'dagi kengaytma orqali: o'sha Chrome'da yangi tab ochiladi."""
    if not USE_EXTENSION:
        return None
    relay = ExtensionRelay()
    if not relay.start() or not relay.wait_for_extension(EXT_WAIT_S):
        log.info("Chrome kengaytmasi ulanmadi (o'rnatilmagan yoki Chrome yopiq).")
        return None
    try:
        browser = pw.chromium.connect_over_cdp(relay.cdp_url, timeout=15_000)
        ctx = browser.contexts[0]
        if not ctx.pages:
            ctx.wait_for_event("page", timeout=5_000)
    except Exception as e:
        log.warning("Kengaytma orqali ulanib bo'lmadi (%s), boshqa usul sinab ko'riladi.", e)
        return None
    if not ctx.pages:
        log.warning("Kengaytma tab ochmadi, boshqa usul sinab ko'riladi.")
        return None
    log.info("Chrome kengaytmasi orqali ulandi: asosiy Chrome'da yangi tab ochildi.")
    return ctx, ctx.pages[0]


def _attach(pw: Playwright) -> tuple[BrowserContext, Page] | None:
    """Ochiq Chrome bo'lsa unga ulanadi va yangi TAB ochadi; bo'lmasa None."""
    if not _cdp_listening(CDP_URL):
        return None
    try:
        browser = pw.chromium.connect_over_cdp(CDP_URL, timeout=5_000)
    except PWError as e:
        log.warning("Ochiq Chrome'ga ulanib bo'lmadi (%s), yangi oyna ochiladi.", e)
        return None
    ctx = browser.contexts[0] if browser.contexts else browser.new_context()
    log.info("Ochiq Chrome'ga ulandi (%s): yangi tab ochiladi.", CDP_URL)
    return ctx, ctx.new_page()


def launch(pw: Playwright, profile_dir: Path) -> tuple[BrowserContext, Page, ResponseWatcher]:
    global _attached
    profile_dir.mkdir(parents=True, exist_ok=True)
    attached = _attach_extension(pw) or _attach(pw)
    _attached = attached is not None
    if attached:
        # Mavjud oynada viewport/locale/timezone'ni o'zgartirib bo'lmaydi: Chrome'ning o'z sozlamalari qoladi.
        ctx, page = attached
    else:
        ctx = pw.chromium.launch_persistent_context(
            user_data_dir=str(profile_dir),
            channel="chrome",
            headless=False,
            locale="uz-UZ",
            timezone_id="Asia/Tashkent",
            viewport={"width": 1366, "height": 860},
        )
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
    global _session_file
    _session_file = profile_dir / "eticket_session.json"
    if _session_file.exists():
        try:
            data = json.loads(_session_file.read_text(encoding="utf-8"))
            data = {k: v for k, v in data.items() if k in AUTH_KEYS}
            ctx.add_init_script(_RESTORE_JS % {"origin": json.dumps(SESSION_ORIGIN), "data": json.dumps(data)})
            log.info("Saqlangan sessiya tiklanadi (%s).", _session_file.name)
        except Exception as e:
            log.warning("Saqlangan sessiyani o'qib bo'lmadi: %s", e)
    page.set_default_timeout(15_000)
    watcher = ResponseWatcher()
    page.on("response", watcher)
    return ctx, page, watcher


def close(ctx: BrowserContext, page: Page) -> None:
    """Ulangan Chrome'da faqat o'z tabimizni, aks holda butun brauzerni yopadi."""
    if _attached:
        page.close()
    else:
        ctx.close()


def save_session(page: Page) -> None:
    """Kirilgandan keyin sessionStorage'ni faylga saqlaydi (faqat shu kompyuterda, chmod 600)."""
    if _session_file is None or not page.url.startswith(SESSION_ORIGIN):
        return
    try:
        data = page.evaluate(
            "keys => Object.fromEntries(Object.entries(sessionStorage).filter(([k]) => keys.includes(k)))",
            list(AUTH_KEYS))
        if not data.get("token"):
            return
        _session_file.write_text(json.dumps(data), encoding="utf-8")
        _session_file.chmod(0o600)
        log.info("Sessiya saqlandi: keyingi ishga tushirishda qayta kirish shart emas.")
    except Exception as e:
        log.warning("Sessiyani saqlab bo'lmadi: %s", e)


def snapshot(page: Page, stage: str) -> Path | None:
    """Skrinshot + HTML dump (tuzatish uchun)."""
    try:
        SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
        stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
        png = SCREENSHOT_DIR / f"{stamp}_{stage}.png"
        page.screenshot(path=str(png), full_page=True)
        (SCREENSHOT_DIR / f"{stamp}_{stage}.html").write_text(page.content(), encoding="utf-8")
        log.info("Skrinshot: %s", png)
        return png
    except Exception as e:
        log.warning("Skrinshot olinmadi: %s", e)
        return None
