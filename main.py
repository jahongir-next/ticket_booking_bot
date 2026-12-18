#!/usr/bin/env python3
"""eticket.uzrailpass.uz: joy chiqishini kuzatib, avtomatik bron qilish (TO'LOVSIZ).

Ishlatish:
    python main.py                                   # config.yaml bo'yicha haqiqiy kuzatuv
    python main.py --dry-run --date 2026-12-14 --times 21:45   # sinov: band qilish bosilmaydi
    python main.py --dry-run --debug ...             # muhim bosqichlarda Playwright Inspector (page.pause)
"""
from __future__ import annotations

import argparse
import json
import random
import signal
import sys
import time
from pathlib import Path

from playwright.sync_api import Page, sync_playwright

from ticket_bot import booking, guards, search, seats
from ticket_bot.browser import ResponseWatcher, close, launch, snapshot
from ticket_bot.config import Config, ConfigError, load_config
from ticket_bot.logger import log, setup_logging
from ticket_bot.notifier import Notifier
from ticket_bot.ratelimit import RateLimiter, page_sleeper

ROOT = Path(__file__).resolve().parent
COOLDOWN_NO_CAR_TYPE = 60      # poyezdda kerakli vagon turi bo'lmasa, uni shuncha soniya o'tkazib yuboramiz
COOLDOWN_AFTER_FAIL = 15
REQUEST_TIMES = ROOT / "logs" / "request_times.json"   # trains/list so'rov vaqtlari (restartlar orasida ham)
STRIKE_RESET = 30 * 60   # shuncha vaqt 429 bo'lmasa, backoff boshidan boshlanadi


def make_limiter(cfg: Config) -> RateLimiter:
    return RateLimiter(REQUEST_TIMES, cfg.max_per_minute, cfg.max_per_5min)


def parse_args():
    p = argparse.ArgumentParser(description="Poyezd bileti kuzatuvchi")
    p.add_argument("--config", default=str(ROOT / "config.yaml"))
    p.add_argument("--dry-run", action="store_true", help="Hamma bosqich, lekin 'Joylarni band qilish' bosilmaydi")
    p.add_argument("--date", help="Sanani almashtirish, masalan 2026-12-14")
    p.add_argument("--times", help="Vaqtlarni almashtirish, masalan '21:45,00:20'")
    p.add_argument("--from", dest="from_station", help="Qayerdan, masalan Toshkent")
    p.add_argument("--to", dest="to_station", help="Qayerga, masalan Urganch")
    p.add_argument("--passenger", help="Saqlangan yo'lovchi ismi, masalan 'Jahongir Jumaniyozov'")
    p.add_argument("--car-types", help="Vagon turlari: PLASKARTLI,KUPE (tartib: Plaskart -> Kupe)")
    p.add_argument("--car-type", dest="car_types", help=argparse.SUPPRESS)  # eski nom
    p.add_argument("--berths", help="Afzal o'rin turlari: pastki,tepa")
    p.add_argument("--debug", action="store_true", help="Batafsil log + bosqichlarda page.pause()")
    p.add_argument("--list-trains", action="store_true",
                   help="Yo'nalish/sanadagi barcha reyslarni JSON qilib chiqarib, to'xtaydi (bron yo'q)")
    return p.parse_args()


class Bot:
    def __init__(self, cfg: Config, page: Page, watcher: ResponseWatcher, notifier: Notifier,
                 dry_run: bool, debug: bool):
        self.cfg, self.page, self.watcher, self.n = cfg, page, watcher, notifier
        self.dry_run, self.debug = dry_run, debug
        self.checks = 0
        self.errors = 0
        self.cooldown: dict[str, float] = {}
        self.limiter = make_limiter(cfg)
        self.throttle = page_sleeper(page)
        self.strikes = 0
        self.last_request = 0.0
        self.last_strike = 0.0
        types = "/".join(seats.CAR_LABEL.get(c, c) for c in cfg.car_types)
        self.prefs = f"{types}, {'/'.join(cfg.berths)} afzal"

    def pause(self, where: str):
        if self.debug:
            log.info("[debug] page.pause(): %s — Inspector'da 'Resume' bosing.", where)
            self.page.pause()

    def sleep_poll(self):
        # Oraliq so'rov BOSHIDAN o'lchanadi: tab bosish/skan vaqti ham shunga kiradi
        delay = self.cfg.poll_interval + random.uniform(0, self.cfg.poll_jitter)
        remaining = delay - (time.time() - self.last_request)
        if remaining > 0:
            self.page.wait_for_timeout(remaining * 1000)

    def check_anomaly(self, expect_path: str | None):
        if guards.is_auth_url(self.page.url):
            guards.ensure_logged_in(self.page, self.n)
            return True
        reason = guards.detect_anomaly(self.page, self.watcher, expect_path)
        if guards.is_rate_limit(reason):
            now = time.time()
            self.strikes = self.strikes + 1 if now - self.last_strike < STRIKE_RESET else 1
            self.last_strike = now
            self.limiter.penalize()
            guards.wait_rate_limited(self.page, self.watcher, self.n, self.strikes)
            return True
        if reason:
            log.warning("Anomaliya: %s", reason)
            guards.wait_until_resolved(self.page, self.watcher, self.n, reason, expect_path)
            return True
        return False

    # ------------------------------------------------------------------ asosiy tsikl
    def run(self) -> bool:
        cfg = self.cfg
        need_search = True
        mode = " [DRY-RUN]" if self.dry_run else ""
        self.n.send(f"🚆 Kuzatuv boshlandi{mode}: {cfg.from_station} → {cfg.to_station}, "
                    f"{cfg.date:%d.%m.%Y}, {'/'.join(cfg.target_times)}, {self.prefs}")
        while True:
            try:
                if need_search:
                    self.limiter.acquire(self.throttle)
                    search.initial_search(self.page, cfg)
                    need_search = False
                    self.pause("qidiruv natijalari")

                if self.check_anomaly("trains-page"):
                    need_search = True
                    continue

                self.limiter.acquire(self.throttle)
                self.last_request = time.time()
                status = search.refresh(self.page, cfg.date)
                self.checks += 1
                if status in (403, 429):
                    self.check_anomaly("trains-page")
                    need_search = True
                    continue

                cards = search.scan_trains(self.page, cfg.target_times)
                summary = ", ".join(f"{c.time}:{'BOR' if c.available else 'yoq'}" for c in cards) or "kartochka topilmadi"
                log.info("Tekshiruv #%d (HTTP %s): %s", self.checks, status, summary)
                if not cards and self.checks % 20 == 1:
                    log.warning("Maqsadli vaqtdagi kartochkalar topilmadi. Vaqtlar to'g'rimi? Skrinshot olaman.")
                    snapshot(self.page, "no_cards")
                if self.checks % 100 == 0:
                    log.info("Tirik: %d ta tekshiruv, %d ta xato.", self.checks, self.errors)

                # target_times tartibida ustuvorlik
                order = {t: i for i, t in enumerate(cfg.target_times)}
                for card in sorted((c for c in cards if c.available), key=lambda c: order.get(c.time, len(order))):
                    key = f"{card.time}|{card.number}"
                    if self.cooldown.get(key, 0) > time.time():
                        continue
                    hint = card.car_type_hint(cfg.car_types)
                    if hint is False:
                        # Kartochka faqat hozir joyi bor vagon turlarini ko'rsatadi (masalan faqat Lyuks).
                        # Cooldown qo'ymaymiz: Plaskart/Kupe joyi keyingi tekshiruvda chiqib qolishi mumkin.
                        if self.checks % 20 == 1:
                            log.info("%s poyezdida hozircha %s yo'q (kartochka bo'yicha), kuzatishda davom etaman.",
                                     card.time, "/".join(cfg.car_types))
                        continue
                    log.info("JOY BOR: %s (poyezd %s). Bron qilishga o'tyapman.", card.time, card.number)
                    if self.try_book(card):
                        return True
                    need_search = True
                    break

                self.errors = 0
                if not need_search:
                    self.sleep_poll()
            except KeyboardInterrupt:
                raise
            except Exception as e:
                if "has been closed" in str(e) or self.page.is_closed():
                    log.error("Brauzer oynasi yopildi — bot to'xtadi. Tekshiruvlar: %d", self.checks)
                    self.n.send("⛔ Brauzer oynasi yopildi, bot to'xtadi. Qayta ishga tushiring.")
                    return False
                self.errors += 1
                log.exception("Xatolik (#%d): %s", self.errors, e)
                snapshot(self.page, "error")
                self.n.send(f"❗ Xatolik: {type(e).__name__}: {str(e)[:300]}\nQidiruvni qaytadan boshlayman.",
                            key="error:" + type(e).__name__, min_gap=300)
                if self.errors == 3:
                    # Rate-limit'siz aniq ogohlantirish: muammo o'z-o'zidan ketmayapti
                    self.n.send(f"🚨 Bot 3 marta ketma-ket xatoga uchradi ({type(e).__name__}: {str(e)[:150]}). "
                                f"Tekshiring — joy chiqsa ham bron qila olmasligi mumkin.")
                if self.debug:
                    self.pause("xatolikdan keyin")
                need_search = True
                self.page.wait_for_timeout(min(60, 5 * self.errors) * 1000)

    # ------------------------------------------------------------------ bron
    def try_book(self, card: search.TrainCard) -> bool:
        key = f"{card.time}|{card.number}"
        page = self.page
        try:
            search.click_select(card)
            page.wait_for_load_state("domcontentloaded")
            page.wait_for_timeout(1000)
            if guards.is_auth_url(page.url):
                guards.ensure_logged_in(page, self.n)
                return False
            self.check_anomaly(None)
            self.pause("vagon sahifasi")

            choice = seats.pick_seat(page, self.cfg.car_types, self.cfg.berths, debug=self.debug)
            seats.continue_to_passenger(page)

            self.check_anomaly(None)
            self.pause("yo'lovchi formasi")
            booking.fill_passenger(page, self.cfg.passenger_name, self.cfg.passenger)
            booking.uncheck_extras(page)

            details = (f"Poyezd: {card.number}, ketish {card.time}, {self.cfg.date:%d.%m.%Y}\n"
                       f"{seats.CAR_LABEL.get(choice.car_type, choice.car_type)}, vagon: {choice.car}, o'rin: {choice.seat} ({choice.berth})")

            if self.dry_run:
                page.wait_for_timeout(1000)
                ready = booking.book_button_enabled(page)
                shot = snapshot(page, "dry_run_passenger")
                self.n.send(f"🧪 DRY-RUN muvaffaqiyatli: hamma bosqich o'tdi, 'Joylarni band qilish' BOSILMADI.\n"
                            f"{details}\n'Joylarni band qilish' tugmasi faol: {'ha' if ready else 'YOQ'}\n"
                            f"Skrinshot: {shot}")
                return True

            info = booking.book(page, self.cfg.confirm_timeout)
            snapshot(page, "confirm_page")
            train = info.train or card.number
            self.n.send(
                "✅ JOY BAND QILINDI!\n"
                f"Poyezd: {train}, ketish {card.time}, {self.cfg.date:%d.%m.%Y}\n"
                f"{seats.CAR_LABEL.get(choice.car_type, choice.car_type)}, vagon: {choice.car}, o'rin: {choice.seat} ({choice.berth})\n"
                f"Narx: {info.price}\n"
                f"Bekor bo'lguncha: {info.timer}\n"
                "⚠️ TO'LOVNI TEZ QILING! Ochiq Chrome oynasida 'Tasdiqlash'ni o'zingiz bosing."
            )
            return True
        except (seats.NoSeats, booking.BookingFailed) as e:
            log.warning("Bron bo'lmadi: %s — qidiruvga qaytaman.", e)
            snapshot(page, "booking_failed")
            self.n.send(f"↩️ {card.time} poyezdida bron bo'lmadi: {e}. Kuzatuv davom etmoqda.",
                        key="bookfail", min_gap=120)
            cd = COOLDOWN_NO_CAR_TYPE if isinstance(e, seats.NoSeats) and "tugmasi topilmadi" in str(e) \
                else COOLDOWN_AFTER_FAIL
            self.cooldown[key] = time.time() + cd
            return False


def _safe_close(ctx, page) -> None:
    try:
        close(ctx, page)
    except Exception:
        pass  # foydalanuvchi oynani o'zi yopgan bo'lishi mumkin


def _sigterm(*_):
    raise KeyboardInterrupt


def list_trains(cfg: Config) -> int:
    """Faqat qidiruv: barcha reyslarni bitta qatorda JSON qilib chiqaradi (veb-panel uchun)."""
    with sync_playwright() as pw:
        ctx, page, _ = launch(pw, cfg.profile_dir)
        try:
            # Reyslar sahifasi kirishni talab qiladi: sessiya tugagan bo'lsa, foydalanuvchi qo'lda kiradi
            guards.ensure_logged_in(page, Notifier("", ""))
            make_limiter(cfg).acquire(page_sleeper(page))
            search.initial_search(page, cfg)
            page.wait_for_timeout(1500)
            trains = search.list_trains(page)
            if not trains:
                snapshot(page, "list_trains_empty")
            log.info("Reyslar: %s", ", ".join(f"{t['time']} {t['number']}" for t in trains) or "topilmadi")
            print("TRAINS_JSON: " + json.dumps(trains, ensure_ascii=False), flush=True)
            return 0
        except Exception as e:
            log.error("Reyslarni yuklab bo'lmadi: %s", e)
            snapshot(page, "list_trains_error")
            return 1
        finally:
            _safe_close(ctx, page)


def main() -> int:
    signal.signal(signal.SIGTERM, _sigterm)
    args = parse_args()
    setup_logging(ROOT / "logs", debug=args.debug)
    try:
        cfg = load_config(args.config, date=args.date, times=args.times, from_station=args.from_station,
                          to_station=args.to_station, passenger=args.passenger, car_types=args.car_types,
                          berths=args.berths)
    except ConfigError as e:
        log.error("Sozlama xatosi: %s", e)
        return 2
    if args.list_trains:
        return list_trains(cfg)
    notifier = Notifier(cfg.telegram_bot_token, cfg.telegram_chat_id)
    log.info("Sozlamalar: %s -> %s, %s, %s, %s, interval %.1f s, limit %d/min %d/5min%s", cfg.from_station, cfg.to_station,
             cfg.date, cfg.target_times, f"{cfg.car_types} {cfg.berths}", cfg.poll_interval,
             cfg.max_per_minute, cfg.max_per_5min, " [DRY-RUN]" if args.dry_run else "")

    with sync_playwright() as pw:
        ctx, page, watcher = launch(pw, cfg.profile_dir)
        bot = Bot(cfg, page, watcher, notifier, args.dry_run, args.debug)
        try:
            guards.ensure_logged_in(page, notifier)
            ok = bot.run()
        except KeyboardInterrupt:
            log.info("To'xtatildi (Ctrl+C). Tekshiruvlar: %d", bot.checks)
            _safe_close(ctx, page)
            return 130

        if ok:
            # Brauzerni ochiq qoldiramiz: to'lov shu oynada qilinadi.
            tail = ("Natijani ko'rib chiqing." if args.dry_run else "To'lovni o'zingiz qiling.")
            try:
                if sys.stdin and sys.stdin.isatty():
                    input(f"\n>>> Brauzer ochiq qoldirildi. {tail} Yopish uchun Enter bosing.\n")
                else:
                    # Veb-panel orqali ishga tushirilgan: 'To'xtatish' bosilguncha (SIGTERM) kutamiz
                    log.info("Brauzer ochiq qoldirildi. %s Yopish uchun panelda 'To'xtatish'ni bosing.", tail)
                    while True:
                        time.sleep(1)
            except (KeyboardInterrupt, EOFError):
                pass
        _safe_close(ctx, page)
    return 0


if __name__ == "__main__":
    sys.exit(main())
