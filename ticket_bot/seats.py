"""Vagon sahifasi (/uz/pages/cars-page): vagon turi, vagon va o'rin tanlash."""
from __future__ import annotations

import re
from dataclasses import dataclass

from playwright.sync_api import Page, expect

from .dom import mark_minimal, scan_seats
from .logger import log

# Ikkala vagon turida: toq raqam = pastki, juft = tepa.
# Plaskart: kupe ichi 1..36, yon o'rinlar 37..54. Kupe: 1..36.
BERTH_FILTER = {"pastki": "Faqat pastki", "tepa": "Faqat tepasi"}
CAR_LABEL = {"PLASKARTLI": "Plaskart", "KUPE": "Kupe"}

CONTINUE_BTN = re.compile(r"Davom\s+etish", re.I)


class NoSeats(Exception):
    """Joy qolmagan yoki boshqa odam olib qo'ydi — qidiruvga qaytish kerak."""


@dataclass
class SeatChoice:
    car_type: str
    car: str
    seat: int
    lower: bool

    @property
    def berth(self) -> str:
        return "pastki" if self.lower else "tepa"


def is_lower(num: int) -> bool:
    return num % 2 == 1


def berth_order(berths: list[str]) -> list[str]:
    """Belgilangan o'rin turlari avval, qolgani zaxira (afzallik, cheklov emas)."""
    first = [b for b in ("pastki", "tepa") if b in berths]
    return first + [b for b in ("pastki", "tepa") if b not in first]


def candidates(free: list[dict], berth: str) -> list[dict]:
    """Bo'sh o'rinlardan berilgan turdagilar, o'sish tartibida (Plaskartda kupe ichi yon o'rinlardan oldin)."""
    want_lower = berth == "pastki"
    return sorted((s for s in free if is_lower(s["num"]) == want_lower), key=lambda s: s["num"])


def _choose_car_type(page: Page, car_type: str) -> None:
    rx = re.compile(rf"{re.escape(car_type)}\s*:?\s*(\d+)\s*ta\s*joy", re.I)
    btn = page.get_by_role("button", name=rx).or_(page.get_by_text(rx)).first
    try:
        btn.wait_for(state="visible", timeout=20_000)
    except Exception as e:
        raise NoSeats(f"{car_type} tugmasi topilmadi (bu poyezdda bunday vagon yo'q?)") from e
    m = rx.search(btn.inner_text())
    count = int(m.group(1)) if m else -1
    log.info("%s: %s ta joy", car_type, count if count >= 0 else "?")
    if count == 0:
        raise NoSeats(f"{car_type}: 0 ta joy")
    btn.click()
    page.wait_for_timeout(700)


def _apply_filter(page: Page, name: str) -> bool:
    rx = re.compile(rf"^\s*{name}\s*$", re.I)
    f = (page.get_by_role("button", name=rx).or_(page.get_by_role("radio", name=rx))
         .or_(page.get_by_role("tab", name=rx)).or_(page.get_by_text(rx))).filter(visible=True)
    if f.count() == 0:
        log.debug("Filtr topilmadi: %s", name)
        return False
    f.first.click()
    page.wait_for_timeout(500)
    return True


def _free_seats(page: Page, debug: bool) -> list[dict]:
    seats = scan_seats(page)
    if debug:
        log.debug("Joylar: %s", [(s["num"], s["free"], s["why"]) for s in seats])
    # Bir raqam bir necha marta chiqsa, bo'sh deb aniqlanganini olamiz
    best: dict[int, dict] = {}
    for s in seats:
        if s["free"] and s["num"] not in best:
            best[s["num"]] = s
    return list(best.values())


def _try_click_seat(page: Page, seat: dict) -> bool:
    seat["locator"].click()
    btn = page.get_by_role("button", name=CONTINUE_BTN)
    try:
        expect(btn).to_be_enabled(timeout=4_000)
        return True
    except AssertionError:
        log.info("O'rin %s bosildi, lekin 'Davom etish' faollashmadi.", seat["num"])
        return False


def _cars(page: Page) -> list[tuple[str, int, object]]:
    cars = mark_minimal(page, r"\b\d{1,2}\s*vagon\b", r"\d+\s*joy", attr="data-tb-car")
    parsed = []
    for loc, text in cars:
        m = re.search(r"(\d{1,2})\s*vagon", text, re.I)
        j = re.search(r"(\d+)\s*joy", text, re.I)
        free = int(j.group(1)) if j else -1
        if free != 0:
            parsed.append((m.group(1) if m else "?", free, loc))
    return parsed


def pick_seat(page: Page, car_types: list[str], berths: list[str], debug: bool = False) -> SeatChoice:
    """Tartib: har vagon turi (Plaskart -> Kupe) ichida o'rin turlari (afzal -> zaxira), har birida barcha vagonlar."""
    page.wait_for_url("**/cars-page**", timeout=30_000)
    page.wait_for_load_state("networkidle", timeout=30_000)
    order = berth_order(berths)

    for car_type in car_types:
        try:
            _choose_car_type(page, car_type)
        except NoSeats as e:
            log.info("%s — keyingi vagon turiga o'taman.", e)
            continue
        cars = _cars(page)
        log.info("%s vagonlari: %s", CAR_LABEL.get(car_type, car_type), [(c, f) for c, f, _ in cars])

        for berth in order:
            for car, _free, loc in cars:
                loc.click()
                page.wait_for_timeout(800)
                if not _apply_filter(page, BERTH_FILTER[berth]):
                    _apply_filter(page, "Hammasi")
                free = _free_seats(page, debug)
                cands = candidates(free, berth)
                log.info("%s, vagon %s, %s: bo'sh o'rinlar %s", CAR_LABEL.get(car_type, car_type), car, berth,
                         [s["num"] for s in cands])
                for s in cands[:5]:
                    if _try_click_seat(page, s):
                        choice = SeatChoice(car_type=car_type, car=car, seat=s["num"], lower=is_lower(s["num"]))
                        log.info("Tanlandi: %s, vagon %s, o'rin %s (%s)", CAR_LABEL.get(car_type, car_type),
                                 car, choice.seat, choice.berth)
                        return choice
    raise NoSeats("Tanlangan vagon turlarida bo'sh o'rin topilmadi")


def continue_to_passenger(page: Page) -> None:
    page.get_by_role("button", name=CONTINUE_BTN).click()
