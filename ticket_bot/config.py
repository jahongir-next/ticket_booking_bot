"""config.yaml + .env yuklash va tekshirish."""
from __future__ import annotations

import datetime as dt
import os
import re
from dataclasses import dataclass
from pathlib import Path

import yaml
from dotenv import load_dotenv

from . import passenger as passenger_store
from .passenger import PassengerInfo

MIN_POLL_INTERVAL = 3.0
BASE_URL = "https://eticket.uzrailpass.uz"
TRAINS_URL = f"{BASE_URL}/uz/pages/trains-page"
LOGIN_URL = f"{BASE_URL}/uz/auth/login"


class ConfigError(Exception):
    pass


@dataclass
class Config:
    from_station: str
    to_station: str
    date: dt.date
    target_times: list[str]
    car_types: list[str]      # tartib = ustuvorlik, masalan ["PLASKARTLI", "KUPE"]
    berths: list[str]         # afzal o'rin turlari: ["pastki"], ["tepa"] yoki ikkalasi
    passenger_name: str
    poll_interval: float
    poll_jitter: float
    confirm_timeout: int
    max_per_minute: int
    max_per_5min: int
    telegram_bot_token: str
    telegram_chat_id: str
    profile_dir: Path
    passenger: PassengerInfo | None = None   # saqlangan ro'yxatda bo'lmasa forma shu bilan to'ldiriladi


def _parse_date(value) -> dt.date:
    if isinstance(value, dt.date):
        return value
    s = str(value).strip()
    for fmt in ("%Y-%m-%d", "%d.%m.%Y"):
        try:
            return dt.datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    raise ConfigError(f"Sana formati noto'g'ri: {value!r} (YYYY-MM-DD kerak)")


def _parse_times(value) -> list[str]:
    if isinstance(value, str):
        value = [v for v in re.split(r"[,\s]+", value) if v]
    if list(value or []) == ["*"]:
        return ["*"]  # istalgan reys
    times = []
    for t in value or []:
        t = str(t).strip()
        if not re.fullmatch(r"\d{1,2}:\d{2}", t):
            raise ConfigError(f"Vaqt formati noto'g'ri: {t!r} (HH:MM kerak)")
        h, m = t.split(":")
        times.append(f"{int(h):02d}:{m}")
    if not times:
        raise ConfigError("target_times bo'sh")
    return times


CAR_TYPES = ("PLASKARTLI", "KUPE")
BERTHS = ("pastki", "tepa")


def _as_list(value) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [v.strip() for v in value.split(",") if v.strip()]
    return [str(v).strip() for v in value if str(v).strip()]


def _parse_car_types(value) -> list[str]:
    out = []
    for v in _as_list(value):
        v = v.upper()
        if v not in CAR_TYPES:
            raise ConfigError(f"Noma'lum vagon turi: {v!r} (PLASKARTLI yoki KUPE)")
        if v not in out:
            out.append(v)
    out.sort(key=CAR_TYPES.index)  # tartib doim: Plaskart -> Kupe
    if not out:
        raise ConfigError("Kamida bitta vagon turini tanlang (PLASKARTLI/KUPE)")
    return out


def _parse_berths(value) -> list[str]:
    out = []
    for v in _as_list(value):
        v = v.lower()
        if v not in BERTHS:
            raise ConfigError(f"Noma'lum o'rin turi: {v!r} (pastki yoki tepa)")
        if v not in out:
            out.append(v)
    out.sort(key=BERTHS.index)  # tartib doim: pastki -> tepa
    if not out:
        raise ConfigError("Kamida bitta o'rin turini tanlang (pastki/tepa)")
    return out


def load_config(path: str | Path, *, date: str | None = None, times: str | None = None,
                from_station: str | None = None, to_station: str | None = None,
                passenger: str | None = None, car_types: str | list | None = None,
                berths: str | list | None = None) -> Config:
    path = Path(path)
    root = path.resolve().parent
    load_dotenv(root / ".env")
    if not path.exists():
        raise ConfigError(f"{path} topilmadi. `cp config.example.yaml config.yaml` qiling.")
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}

    poll = float(raw.get("poll_interval", 5))
    if poll < MIN_POLL_INTERVAL:
        raise ConfigError(
            f"poll_interval={poll} juda kichik. Bloklanmaslik uchun kamida {MIN_POLL_INTERVAL} soniya bo'lishi kerak."
        )

    # Eski sozlamalar bilan moslik: car_type (bitta) va prefer_lower
    raw_types = car_types or raw.get("car_types") or raw.get("car_type") or "PLASKARTLI"
    if berths:
        raw_berths = berths
    elif raw.get("berths"):
        raw_berths = raw["berths"]
    else:
        raw_berths = ["pastki"] if raw.get("prefer_lower", True) else ["pastki", "tepa"]

    cfg = Config(
        from_station=str(from_station or raw.get("from", "Toshkent")).strip(),
        to_station=str(to_station or raw.get("to", "Urganch")).strip(),
        date=_parse_date(date or raw.get("date")),
        target_times=_parse_times(times or raw.get("target_times")),
        car_types=_parse_car_types(raw_types),
        berths=_parse_berths(raw_berths),
        passenger_name=str(passenger or raw.get("passenger_name", "")).strip(),
        poll_interval=poll,
        poll_jitter=max(0.0, float(raw.get("poll_jitter", 2))),
        confirm_timeout=int(raw.get("confirm_timeout", 90)),
        max_per_minute=max(1, int(raw.get("max_per_minute", 10))),
        max_per_5min=max(1, int(raw.get("max_per_5min", 45))),
        telegram_bot_token=str(raw.get("telegram_bot_token") or os.getenv("TELEGRAM_BOT_TOKEN") or "").strip(),
        telegram_chat_id=str(raw.get("telegram_chat_id") or os.getenv("TELEGRAM_CHAT_ID") or "").strip(),
        profile_dir=root / "chrome-profile",
        passenger=passenger_store.load(),
    )
    if not cfg.passenger_name and cfg.passenger:
        cfg.passenger_name = cfg.passenger.full_name
    if not cfg.passenger_name:
        raise ConfigError("passenger_name bo'sh")
    return cfg
