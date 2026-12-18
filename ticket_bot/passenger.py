"""Yo'lovchi ma'lumotlari: saqlangan yo'lovchilar ro'yxatida bo'lmasa, forma shular bilan to'ldiriladi.

Ma'lumot faqat shu kompyuterdagi passenger.json faylida saqlanadi (chmod 600) va buyruq qatoriga
uzatilmaydi (pasport raqami `ps` da ko'rinmasin).
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
from dataclasses import asdict, dataclass
from pathlib import Path

PASSENGER_FILE = Path(__file__).resolve().parent.parent / "passenger.json"
GENDERS = ("erkak", "ayol")
# O'zbekiston passporti / ID-karta: 2 harf + 7 raqam (AA1234567)
DOC_RE = re.compile(r"^[A-Z]{2}\d{7}$")


@dataclass
class PassengerInfo:
    lastname: str
    firstname: str
    midname: str
    birth_date: str   # YYYY-MM-DD
    gender: str       # erkak | ayol
    doc: str          # AA1234567

    @property
    def full_name(self) -> str:
        return f"{self.firstname} {self.lastname}".strip()

    @property
    def birth_ddmmyyyy(self) -> str:
        return dt.date.fromisoformat(self.birth_date).strftime("%d%m%Y")


def normalize(raw: dict) -> dict:
    out = {k: str(raw.get(k) or "").strip() for k in ("lastname", "firstname", "midname", "birth_date", "gender", "doc")}
    out["gender"] = out["gender"].lower()
    out["doc"] = re.sub(r"[\s\-]", "", out["doc"]).upper()
    return out


def is_empty(raw: dict) -> bool:
    return not any(normalize(raw).values())


def validate(raw: dict) -> list[str]:
    d = normalize(raw)
    errors = []
    if not d["lastname"] or not d["firstname"]:
        errors.append("Yo'lovchi: Familiya va Ismni kiriting")
    try:
        b = dt.date.fromisoformat(d["birth_date"])
        if not dt.date(1900, 1, 1) <= b <= dt.date.today():
            errors.append("Yo'lovchi: tug'ilgan sana noto'g'ri")
    except ValueError:
        errors.append("Yo'lovchi: tug'ilgan sanani kiriting")
    if d["gender"] not in GENDERS:
        errors.append("Yo'lovchi: jinsni tanlang")
    if not DOC_RE.match(d["doc"]):
        errors.append("Yo'lovchi: pasport seriya va raqami AA1234567 ko'rinishida bo'lsin")
    return errors


def load() -> PassengerInfo | None:
    try:
        d = normalize(json.loads(PASSENGER_FILE.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return None
    return None if validate(d) else PassengerInfo(**d)


def load_raw() -> dict:
    p = load()
    return asdict(p) if p else {}


def save(raw: dict) -> None:
    d = normalize(raw)
    fd = os.open(PASSENGER_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=2)
    os.chmod(PASSENGER_FILE, 0o600)


def clear() -> None:
    PASSENGER_FILE.unlink(missing_ok=True)
