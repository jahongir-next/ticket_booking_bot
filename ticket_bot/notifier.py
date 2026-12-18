"""Telegram xabarlari. Xatolik bo'lsa ham bot ishini to'xtatmaydi."""
from __future__ import annotations

import time

import requests

from .logger import log


class Notifier:
    def __init__(self, token: str, chat_id: str):
        self.token = token
        self.chat_id = chat_id
        self._last_sent: dict[str, float] = {}
        if not (token and chat_id):
            log.warning("Telegram token/chat_id berilmagan: xabarlar faqat logga yoziladi.")

    def send(self, text: str, *, key: str | None = None, min_gap: float = 0) -> bool:
        """key + min_gap: bir xil turdagi xabarni min_gap soniyada bir martadan ko'p yubormaslik."""
        if key and min_gap:
            last = self._last_sent.get(key, 0)
            if time.time() - last < min_gap:
                log.debug("Telegram (o'tkazib yuborildi, %s): %s", key, text)
                return False
            self._last_sent[key] = time.time()

        log.info("Telegram: %s", text.replace("\n", " | "))
        if not (self.token and self.chat_id):
            return False
        try:
            r = requests.post(
                f"https://api.telegram.org/bot{self.token}/sendMessage",
                data={"chat_id": self.chat_id, "text": text, "disable_web_page_preview": "true"},
                timeout=10,
            )
            if r.status_code != 200:
                log.warning("Telegram xatosi %s: %s", r.status_code, r.text[:200])
                return False
            return True
        except requests.RequestException as e:
            log.warning("Telegram yuborilmadi: %s", e)
            return False
