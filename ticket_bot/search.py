"""Qidiruv formasi, kun tabi orqali yangilash va poyezd kartochkalarini tahlil qilish."""
from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass

from playwright.sync_api import Locator, Page
from playwright.sync_api import TimeoutError as PWTimeout

from .config import Config, TRAINS_URL
from .dom import mark_minimal
from .logger import log

MONTHS_SHORT = ["yan", "fev", "mar", "apr", "may", "iyun", "iyul", "avg", "sen", "okt", "noy", "dek"]
MONTHS_FULL = ["yanvar", "fevral", "mart", "aprel", "may", "iyun", "iyul", "avgust",
               "sentabr", "oktabr", "noyabr", "dekabr"]
MONTHS_RU = ["январ", "феврал", "март", "апрел", "ма", "июн", "июл", "август",
             "сентябр", "октябр", "ноябр", "декабр"]

TRAINS_API = "/api/v3/handbook/trains/list"
SELECT_BTN = re.compile(r"Poyezdni\s+tanlash", re.I)
NO_SEATS = re.compile(r"Joylar\s+qolmagan", re.I)


class SearchError(Exception):
    pass


@dataclass
class TrainCard:
    time: str
    available: bool
    text: str
    locator: Locator

    @property
    def number(self) -> str:
        for pat in (r"№\s*([0-9]{2,4}\s?[A-ZА-ЯЎҚҒҲ]{0,2})", r"\b([0-9]{3}[A-ZА-ЯЎҚҒҲ]{1,2})\b",
                    r"\b([0-9]{3})\b"):
            m = re.search(pat, self.text)
            if m:
                return m.group(1).strip()
        return "?"

    def car_type_hint(self, car_types: list[str]) -> bool | None:
        """Kartochkada vagon turlari yozilgan bo'lsa: tanlanganlardan biri bormi? Yozilmagan bo'lsa None."""
        t = self.text.lower()
        patterns = {"PLASKARTLI": r"plats|plask|плац", "KUPE": r"kupe|купе"}
        if any(re.search(patterns[c], t) for c in car_types if c in patterns):
            return True
        if re.search(r"plats|plask|плац|kupe|купе|lyuks|люкс|biznes|ekonom|o.?rindiqli|сидяч|\bsv\b", t):
            return False
        return None


# ---------------------------------------------------------------- qidiruv formasi

def _textbox(page: Page, label: str) -> Locator:
    rx = re.compile(label, re.I)
    return (page.get_by_role("textbox", name=rx)
            .or_(page.get_by_placeholder(rx))
            .or_(page.get_by_role("combobox", name=rx))).first


def _value_ok(tb: Locator, station: str) -> bool:
    try:
        v = (tb.input_value(timeout=2_000) or "").strip().lower()
    except Exception:
        return False
    return v == station.lower() or (v.startswith(station.lower()) and "shimol" not in v)


def _select_station(page: Page, label: str, station: str) -> None:
    tb = _textbox(page, label)
    tb.wait_for(state="visible")
    tb.click()
    page.wait_for_timeout(300)

    # 1) Textbox ostidagi tez tanlash havolasi: textboxning eng yaqin ota-elementi ichidan aniq matn.
    #    exact=True => "Toshkent Shimoliy" tanlanmaydi.
    lit = f'"{station}"' if "'" in station else f"'{station}'"
    group = tb.locator(f"xpath=ancestor::*[.//*[normalize-space(.)={lit}]][1]")
    quick = group.get_by_text(station, exact=True).filter(visible=True)
    if quick.count() > 0:
        quick.first.click()
        page.wait_for_timeout(400)
        if _value_ok(tb, station):
            log.info("%s: %s (tez havola)", label, station)
            return

    # 2) Yozib, chiqqan ro'yxatdan aniq mos variantni tanlash
    tb.fill("")
    tb.press_sequentially(station, delay=60)
    page.wait_for_timeout(1_000)
    opts = (page.get_by_role("option", name=station, exact=True)
            .or_(page.get_by_role("listitem").filter(has_text=re.compile(rf"^\s*{re.escape(station)}\s*$", re.I)))
            .or_(page.get_by_text(station, exact=True))).filter(visible=True)
    if opts.count() > 0:
        opts.last.click()
        page.wait_for_timeout(400)
    if _value_ok(tb, station):
        log.info("%s: %s (ro'yxatdan)", label, station)
        return
    log.warning("%s maydoni qiymatini tasdiqlay olmadim (kutilgan: %s). Skrinshotni tekshiring.", label, station)


def _set_date(page: Page, d: dt.date) -> None:
    """ngbDatepicker: input yashirin, ustidagi ".datepicker__modal" qatlami bosilib kalendar ochiladi.
    Kunlar: role=gridcell, aria-label="seshanba, 30-dekabr, 2026"."""
    page.locator(".datepicker__modal").first.click()
    cal = page.locator("ngb-datepicker").first
    cal.wait_for(state="visible", timeout=10_000)

    day_rx = re.compile(rf"(^|\s){d.day}-{MONTHS_FULL[d.month - 1]},?\s*{d.year}", re.I)
    cell = cal.get_by_role("gridcell", name=day_rx)
    for _ in range(14):
        if cell.count() > 0:
            break
        nxt = cal.get_by_role("button", name=re.compile(r"next month", re.I))
        if nxt.count() == 0 or nxt.is_disabled():
            break
        nxt.click()
        page.wait_for_timeout(250)
    if cell.count() == 0:
        raise SearchError(f"Kalendarda {d} kuni topilmadi")
    cls = cell.first.get_attribute("class") or ""
    if "disabled" in cls:
        raise SearchError(f"Kalendarda {d} kuni tanlab bo'lmaydi (disabled) — sotuv hali ochilmagan bo'lishi mumkin")
    cell.first.click()
    page.wait_for_timeout(400)

    label = re.sub(r"\s+", " ", page.locator(".datepicker .input-label").first.inner_text()).strip().lower()
    if not (re.search(rf"\b0?{d.day}\b", label) and MONTHS_FULL[d.month - 1] in label):
        raise SearchError(f"Sana tanlanmadi: maydonda {label!r}")
    log.info("Sana tanlandi: %s (%s)", d, label)


def day_tab(page: Page, d: dt.date) -> Locator:
    """Natijalar ustidagi kun tabi, masalan "Chor 30 dek"."""
    # Tab matni nol bilan bo'lishi mumkin: "Chor 02 dek"
    rx = re.compile(rf"(^|\D)0?{d.day}\s*{MONTHS_SHORT[d.month - 1]}", re.I)
    return page.locator("li").filter(has_text=rx).filter(visible=True).first


def accept_cookies(page: Page) -> None:
    btn = page.get_by_role("button", name=re.compile(r"^\s*Qabul qilaman\s*$", re.I)) \
        .or_(page.get_by_text(re.compile(r"^\s*Qabul qilaman\s*$", re.I))).filter(visible=True)
    try:
        if btn.count() > 0:
            btn.first.click()
            log.info("Cookie banneri yopildi.")
    except Exception:
        pass


def initial_search(page: Page, cfg: Config) -> None:
    """Formani to'ldirib "Izlash" bosadi (sahifa to'liq qayta yuklanadi)."""
    log.info("Qidiruv: %s -> %s, %s", cfg.from_station, cfg.to_station, cfg.date)
    page.goto(TRAINS_URL, wait_until="domcontentloaded")
    page.wait_for_load_state("networkidle", timeout=30_000)
    accept_cookies(page)
    _select_station(page, "Qayerdan", cfg.from_station)
    _select_station(page, "Qayerga", cfg.to_station)
    _set_date(page, cfg.date)
    page.get_by_role("button", name=re.compile(r"^\s*Izlash\s*$", re.I)).click()
    try:
        page.wait_for_load_state("load", timeout=30_000)
        day_tab(page, cfg.date).wait_for(state="visible", timeout=30_000)
    except PWTimeout as e:
        raise SearchError(f"Qidiruv natijasida {cfg.date} kun tabi chiqmadi") from e
    log.info("Qidiruv natijalari ochildi: %s", page.url)


# ---------------------------------------------------------------- kuzatuv

def refresh(page: Page, d: dt.date) -> int:
    """Kun tabini bosib, POST trains/list javobini kutadi. HTTP statusni qaytaradi."""
    def is_trains(r):
        return TRAINS_API in r.url and r.request.method == "POST"

    tab = day_tab(page, d)
    try:
        with page.expect_response(is_trains, timeout=20_000) as info:
            tab.click()
        resp = info.value
    except PWTimeout:
        # Faol tab bosilganda so'rov ketmasa: qo'shni tabni bosib, keyin qaytamiz
        log.debug("Tab bosilganda so'rov ketmadi, qo'shni tab orqali yangilayman.")
        other = tab.locator("xpath=following-sibling::li[1] | preceding-sibling::li[1]").first
        other.click()
        page.wait_for_timeout(800)
        with page.expect_response(is_trains, timeout=20_000) as info:
            day_tab(page, d).click()
        resp = info.value
    # DOM yangilanishi uchun qisqa pauza
    page.wait_for_timeout(500)
    return resp.status


ANY_TIME = r"Ketish\s*\d{1,2}:\d{2}"
CARD_MUST = r"Poyezdni\s+tanlash|Joylar\s+qolmagan"


def _card_time(text: str) -> str:
    m = re.search(r"Ketish\s*(\d{1,2}):(\d{2})", text, re.I) or re.search(r"\b(\d{1,2}):(\d{2})\b", text)
    return f"{int(m.group(1)):02d}:{m.group(2)}" if m else "?"


def _all_cards(page: Page) -> list[TrainCard]:
    found = mark_minimal(page, ANY_TIME, CARD_MUST, attr="data-tb-all", use_content=True)
    return [TrainCard(time=_card_time(text), available=_select_btn(loc).count() > 0 and not NO_SEATS.search(text),
                      text=text, locator=loc) for loc, text in found]


def list_trains(page: Page) -> list[dict]:
    """Natijalardagi barcha poyezdlar (panelda reys tanlash uchun)."""
    out = []
    for c in _all_cards(page):
        route = re.search(r"[^\n]*(?:→|->)[^\n]*", c.text)
        out.append({"time": c.time, "number": c.number,
                    "route": re.sub(r"\s+", " ", route.group(0)).strip() if route else "",
                    "available": c.available, "sleeper": c.car_type_hint(["PLASKARTLI", "KUPE"])})
    return out


def scan_trains(page: Page, times: list[str]) -> list[TrainCard]:
    if times == ["*"]:
        return _all_cards(page)
    cards: list[TrainCard] = []
    for t in times:
        found = mark_minimal(page, rf"Ketish\s*{re.escape(t)}", r"Poyezdni\s+tanlash|Joylar\s+qolmagan",
                             attr=f"data-tb-train-{t.replace(':', '')}", use_content=True)
        for loc, text in found:
            available = _select_btn(loc).count() > 0 and not NO_SEATS.search(text)
            cards.append(TrainCard(time=t, available=available, text=text, locator=loc))
    return cards


def _select_btn(card: Locator) -> Locator:
    # <a class="btn">: href bo'lmasa "link" roli yo'q, shuning uchun matn bo'yicha zaxira ham bor
    return (card.get_by_role("link", name=SELECT_BTN)
            .or_(card.get_by_role("button", name=SELECT_BTN))
            .or_(card.get_by_text(SELECT_BTN))).filter(visible=True)


def click_select(card: TrainCard) -> None:
    _select_btn(card.locator).first.click()
