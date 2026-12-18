"""Yo'lovchi formasi, qo'shimcha xizmatlar, "Joylarni band qilish" va tasdiqlash sahifasini o'qish.

XAVFSIZLIK: bu modul "Tasdiqlash" tugmasini HECH QACHON bosmaydi va karta ma'lumotlariga tegmaydi.
To'lovni foydalanuvchi o'zi qiladi.
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass

from playwright.sync_api import Page
from playwright.sync_api import TimeoutError as PWTimeout

from .dom import body_text
from .logger import log
from .passenger import PassengerInfo

SAVED_PASSENGERS = re.compile(r"saqlangan\s+yo.?lovchi", re.I)
BOOK_BTN = re.compile(r"Joylarni\s+band\s+qilish", re.I)
CONFIRM_BTN = re.compile(r"^\s*Tasdiqlash\s*$", re.I)   # faqat KUTISH uchun, bosilmaydi!
EXTRAS = [re.compile(r"sug.?urta", re.I), re.compile(r"yashil\s+chipta", re.I)]


class BookingFailed(Exception):
    pass


@dataclass
class ConfirmInfo:
    timer: str
    price: str
    train: str
    text: str


def _norm(s: str) -> str:
    """Lotin yozuvidagi farqlarni tekislash: Jakhongir ~ Jahongir, Xudoyberdi ~ Hudoyberdi, apostroflar."""
    s = s.lower()
    s = re.sub(r"[\'`ʻʼ’‘]", "", s)
    s = s.replace("kh", "h").replace("x", "h")
    return re.sub(r"\s+", " ", s).strip()


def _name_matches(name: str, text: str) -> bool:
    tokens = [t for t in _norm(name).split() if len(t) > 1]
    t = _norm(text)
    return bool(tokens) and all(tok in t for tok in tokens)


def _passenger_filled(page: Page, name: str) -> bool:
    values = page.evaluate(
        "() => Array.from(document.querySelectorAll('input[formcontrolname=lastname], input[formcontrolname=firstname]'))"
        ".map(e => e.value || '').join(' ')"
    )
    return _name_matches(name, values)


def fill_passenger(page: Page, name: str, info: PassengerInfo | None = None) -> None:
    """Avval "saqlangan yo'lovchilar" ro'yxatidan tanlaydi; u yerda bo'lmasa va `info` berilgan bo'lsa,
    formani shu ma'lumotlar bilan o'zi to'ldiradi."""
    sel = page.locator("ng-select").filter(has_text=SAVED_PASSENGERS).first
    try:
        sel.wait_for(state="visible", timeout=30_000)
    except PWTimeout as e:
        raise BookingFailed("Yo'lovchi formasi ('saqlangan yo'lovchilar') chiqmadi") from e

    # Qo'lda to'ldirish imkoni bo'lsa, ro'yxatni uzoq kutmaymiz (joy band qilish poygasida har soniya muhim)
    attempts, wait_s = (2, 3) if info else (4, 5)
    options_seen: list[str] = []
    for attempt in range(attempts):
        if attempt:
            page.keyboard.press("Escape")
            page.wait_for_timeout(1_000)
        sel.locator(".ng-select-container").click()
        opts = page.locator("ng-dropdown-panel [role='option']")
        # Ro'yxat API'dan kechroq kelishi mumkin
        deadline = time.time() + wait_s
        while time.time() < deadline:
            options_seen = [t.strip() for t in opts.all_inner_texts()]
            match = [i for i, t in enumerate(options_seen) if _name_matches(name, t)]
            if match:
                opts.nth(match[0]).click()
                log.info("Yo'lovchi tanlandi: %s", options_seen[match[0]])
                page.wait_for_timeout(800)
                if _passenger_filled(page, name):
                    return
                if info:
                    break  # tanlandi-yu, maydonlar to'lmadi: qo'lda to'ldiramiz
                raise BookingFailed("Yo'lovchi tanlandi, lekin Familiya/Ism maydonlari to'lmadi")
            page.wait_for_timeout(300)
        else:
            log.info("Saqlangan yo'lovchilar ro'yxati (urinish %d): %s", attempt + 1, options_seen)
            continue
        break
    page.keyboard.press("Escape")
    if info:
        _fill_manually(page, info)
        return
    raise BookingFailed(f"Saqlangan yo'lovchilar ro'yxatida '{name}' topilmadi. Ro'yxat: {options_seen}. "
                        f"Panelda yo'lovchi ma'lumotlarini kiritsangiz, forma qo'lda to'ldiriladi.")


def _alnum(s: str) -> str:
    return re.sub(r"[^0-9A-Za-z]", "", s or "").upper()


def _type_masked(inp, text: str, what: str) -> None:
    """Niqobli maydon (KK/OO/YYYY, AA - 1234567): fill() niqobni buzadi, shuning uchun harflab yozamiz."""
    inp.click()
    inp.press("Control+a")
    inp.press("Backspace")
    inp.press_sequentially(text, delay=40)
    if _alnum(inp.input_value()) != _alnum(text):
        raise BookingFailed(f"{what} maydoni to'g'ri to'lmadi (kiritildi: {inp.input_value()!r})")


def _fill_manually(page: Page, p: PassengerInfo) -> None:
    form = page.locator("form.passenger__form").first
    log.info("Saqlangan yo'lovchilarda yo'q: forma qo'lda to'ldirilmoqda (%s).", p.full_name)

    for control, value in (("lastname", p.lastname), ("firstname", p.firstname), ("midname", p.midname)):
        inp = form.locator(f"input[formcontrolname={control}]").first
        inp.fill(value)
        if inp.input_value().strip() != value:
            raise BookingFailed(f"'{control}' maydoni to'lmadi")

    _type_masked(form.locator("input[formcontrolname=birthDay]").first, p.birth_ddmmyyyy, "Tug'ilgan sana")
    form.locator(".gender__man" if p.gender == "erkak" else ".gender__woman").first.click()

    # Faqat standart holat qo'llab-quvvatlanadi: O'zbekiston passporti, O'zbekiston
    doc_type = form.locator("ng-select[formcontrolname=docType] .ng-value-label").first.inner_text()
    country = form.locator("ng-select[formcontrolname=citizenship] .ng-value-label").first.inner_text()
    if "ozbekiston" not in _norm(doc_type) or "ozbekiston" not in _norm(country):
        raise BookingFailed(f"Hujjat turi/davlat kutilmagan: {doc_type!r} / {country!r}")

    doc = form.locator("input[formcontrolname=doc]").first
    _type_masked(doc, p.doc, "Hujjat raqami")
    doc.evaluate("e => e.blur()")
    page.wait_for_timeout(400)

    invalid = form.evaluate(
        "f => Array.from(f.querySelectorAll('[formcontrolname].ng-invalid')).map(e => e.getAttribute('formcontrolname'))"
    )
    if invalid:
        raise BookingFailed(f"Sayt quyidagi maydonlarni qabul qilmadi: {', '.join(invalid)}")
    if "ng-invalid" in (form.get_attribute("class") or ""):
        raise BookingFailed("Forma hali to'liq emas (ehtimol jins tanlanmadi)")
    log.info("Yo'lovchi formasi qo'lda to'ldirildi: %s, %s.", p.full_name, p.gender)


def uncheck_extras(page: Page) -> None:
    """Sug'urta va "Yashil chipta" belgilanmagan bo'lishi kerak."""
    for rx in EXTRAS:
        labels = page.locator("label").filter(has_text=rx).filter(has=page.locator("input[type='checkbox']"))
        n = labels.count()
        if n == 0:
            log.info("'%s' checkbox topilmadi (ehtimol yo'q).", rx.pattern)
            continue
        for i in range(n):
            lab = labels.nth(i)
            cb = lab.locator("input[type='checkbox']").first
            if cb.is_checked():
                lab.locator(".checkmark, .label").first.click()
                page.wait_for_timeout(300)
            if cb.is_checked():
                raise BookingFailed(f"'{rx.pattern}' belgisini olib tashlay olmadim")
        log.info("'%s' belgilanmagan.", rx.pattern)


def book_button_enabled(page: Page) -> bool:
    btn = page.get_by_role("button", name=BOOK_BTN)
    return btn.count() > 0 and btn.first.is_enabled()


def book(page: Page, confirm_timeout: int) -> ConfirmInfo:
    """'Joylarni band qilish' -> tasdiqlash sahifasi to'liq ochilishini kutadi. Tasdiqlash BOSILMAYDI."""
    page.get_by_role("button", name=BOOK_BTN).click()
    log.info("'Joylarni band qilish' bosildi, tasdiqlash sahifasi kutilmoqda (%s s gacha)...", confirm_timeout)
    deadline = time.time() + confirm_timeout
    try:
        page.wait_for_url("**/confirm-page**", timeout=confirm_timeout * 1000)
        remaining = max(5.0, deadline - time.time())
        page.get_by_role("button", name=CONFIRM_BTN).wait_for(state="visible", timeout=remaining * 1000)
    except PWTimeout as e:
        text = body_text(page)[:300]
        raise BookingFailed(f"Tasdiqlash sahifasi ochilmadi. Sahifa: {page.url} | {text}") from e

    page.wait_for_timeout(1_000)
    text = body_text(page)
    timer = re.search(r"bekor\s+bo.?lguncha\D{0,10}(\d{1,2}:\d{2})", text, re.I)
    if not timer:
        timer = re.search(r"\b(\d{1,2}:\d{2})\b(?![^\n]*Ketish)", text)
    price = re.search(r"(\d[\d\s.,]{2,})\s*(so.?m|сум|UZS)", text, re.I)
    train = re.search(r"№\s*([0-9]{2,4}\s?[A-ZА-ЯЎҚҒҲ]{0,2})|\b([0-9]{3}[A-ZА-ЯЎҚҒҲ]{1,2})\b", text)
    return ConfirmInfo(
        timer=timer.group(1) if timer else "?",
        price=(price.group(1).strip() + " so'm") if price else "?",
        train=(train.group(1) or train.group(2)).strip() if train else "",
        text=text,
    )
