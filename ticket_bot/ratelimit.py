"""trains/list so'rovlari uchun mijoz tomonidagi rate limiter.

Sayt ~19-20 so'rov/min (4-5 daqiqada 70-85 ta) tezlikda HTTP 429 qaytardi, shuning uchun
so'rovlarni sliding window bilan cheklaymiz. Vaqtlar faylga saqlanadi: bot qayta ishga
tushganda (yoki veb-panel reyslarni yuklaganda) ham hisob davom etadi.
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Callable

from .logger import log

WINDOWS = (60, 300)          # soniya
SLOWDOWN_SECONDS = 30 * 60   # 429 dan keyin limit shuncha vaqt ikki baravar kamaytiriladi


class RateLimiter:
    def __init__(self, path: Path | None, per_minute: int, per_5min: int,
                 clock: Callable[[], float] = time.time):
        self.path = path
        self.limits = {60: max(1, per_minute), 300: max(1, per_5min)}
        self.clock = clock
        self.slow_until = 0.0
        self.times: list[float] = []
        self._load()

    # ---------------------------------------------------------------- saqlash
    def _load(self) -> None:
        if not self.path or not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text())
            self.times = sorted(float(t) for t in data.get("times", []))
            self.slow_until = float(data.get("slow_until", 0))
        except Exception as e:
            log.debug("request_times o'qilmadi: %s", e)
        self._prune()

    def _save(self) -> None:
        if not self.path:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps({"times": self.times, "slow_until": self.slow_until}))
        except Exception as e:
            log.debug("request_times saqlanmadi: %s", e)

    def _prune(self) -> None:
        cutoff = self.clock() - max(WINDOWS)
        self.times = [t for t in self.times if t > cutoff]

    # ---------------------------------------------------------------- mantiq
    def limit(self, window: int) -> int:
        lim = self.limits[window]
        if self.clock() < self.slow_until:
            lim = max(1, lim // 2)
        return lim

    def wait_needed(self) -> float:
        """Keyingi so'rovgacha kutish kerak bo'lgan soniya (0 = hozir mumkin)."""
        self._prune()
        now = self.clock()
        wait = 0.0
        for w in WINDOWS:
            lim = self.limit(w)
            recent = [t for t in self.times if t > now - w]
            if len(recent) >= lim:
                # eng eski "ortiqcha" so'rov oynadan chiqquncha kutamiz
                wait = max(wait, recent[len(recent) - lim] + w - now)
        return max(0.0, wait)

    def acquire(self, sleep: Callable[[float], None]) -> None:
        """Limit ruxsat bergunicha kutadi va so'rovni qayd etadi."""
        if self.path:
            self._load()  # boshqa jarayon (veb-panel) ham yozgan bo'lishi mumkin
        while (wait := self.wait_needed()) > 0:
            log.info("Rate limit: %.0f s kutaman (oxirgi 1 min: %d, 5 min: %d ta so'rov).",
                     wait, self.count(60), self.count(300))
            sleep(wait + 0.5)
        self.times.append(self.clock())
        self._save()

    def count(self, window: int) -> int:
        now = self.clock()
        return sum(1 for t in self.times if t > now - window)

    def penalize(self) -> None:
        """429 olindi: 30 daqiqa davomida tezlikni ikki baravar kamaytiramiz."""
        self.slow_until = self.clock() + SLOWDOWN_SECONDS
        self._save()
        log.info("429 sababli 30 daqiqa sekinroq ishlayman: %d/min, %d/5min.", self.limit(60), self.limit(300))


def page_sleeper(page) -> Callable[[float], None]:
    return lambda s: page.wait_for_timeout(s * 1000)
