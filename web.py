#!/usr/bin/env python3
"""Lokal veb-panel: yo'nalish, sana va yo'lovchini kiritib botni ishga tushirish.

Ishga tushirish:  python web.py   ->  http://127.0.0.1:8765  (boshqa port: PORT=9000 python web.py)
Faqat shu kompyuterda ochiladi (127.0.0.1), chunki bot sizning Chrome va login sessiyangiz bilan ishlaydi.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import re
import signal
import subprocess
import sys
import threading
from collections import deque
from pathlib import Path

import yaml
from flask import Flask, jsonify, render_template, request

from ticket_bot import passenger as pax_store

ROOT = Path(__file__).resolve().parent
STATIONS = ["Toshkent", "Samarqand", "Buxoro", "Xiva", "Urganch", "Nukus", "Navoiy", "Andijon",
            "Qarshi", "Jizzax", "Termiz", "Guliston", "Qo'qon", "Margilon", "Pop", "Namangan"]

app = Flask(__name__)


class Runner:
    """Bitta bot jarayonini boshqaradi va uning chiqishini xotirada saqlaydi."""

    def __init__(self):
        self.proc: subprocess.Popen | None = None
        self.lines: deque[str] = deque(maxlen=400)
        self.params: dict = {}
        self.started_at: str | None = None
        self.lock = threading.Lock()

    @property
    def running(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    @staticmethod
    def profile_busy() -> bool:
        """chrome-profile boshqa jarayonda (masalan, terminaldagi main.py) ochiqmi?"""
        lock = ROOT / "chrome-profile" / "SingletonLock"
        try:
            pid = int(os.readlink(lock).rsplit("-", 1)[1])
            os.kill(pid, 0)
            return True
        except (OSError, ValueError, IndexError):
            return False

    def start(self, params: dict) -> None:
        with self.lock:
            if self.running:
                raise RuntimeError("Bot allaqachon ishlayapti")
            if self.profile_busy():
                raise RuntimeError("Bot boshqa joyda (masalan, terminalda `python main.py`) ishlayapti. "
                                   "Avval uni to'xtating (Ctrl+C), keyin shu yerdan boshlang.")
            cmd = [sys.executable, "-u", str(ROOT / "main.py"),
                   "--from", params["from"], "--to", params["to"],
                   "--date", params["date"], "--passenger", params["passenger"],
                   "--times", params["times"], "--car-types", ",".join(params["car_types"]),
                   "--berths", ",".join(params["berths"])]
            if params.get("dry_run"):
                cmd.append("--dry-run")
            self.lines.clear()
            self.params = params
            self.started_at = dt.datetime.now().strftime("%H:%M:%S")
            self.proc = subprocess.Popen(
                cmd, cwd=ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT, text=True, bufsize=1,
                env={**os.environ, "PYTHONUNBUFFERED": "1"},
            )
            threading.Thread(target=self._pump, args=(self.proc,), daemon=True).start()

    def _pump(self, proc: subprocess.Popen) -> None:
        assert proc.stdout
        for line in proc.stdout:
            line = line.rstrip()
            if line:
                self.lines.append(line)
        self.lines.append(f"--- Jarayon tugadi (kod {proc.wait()}) ---")

    def stop(self) -> None:
        with self.lock:
            if not self.running:
                return
            self.proc.send_signal(signal.SIGTERM)
            try:
                self.proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                self.proc.kill()

    def status(self) -> dict:
        lines = list(self.lines)
        checks = None
        state = "idle"
        for ln in reversed(lines):
            m = re.search(r"Tekshiruv #(\d+)", ln)
            if m:
                checks = int(m.group(1))
                break
        text = "\n".join(lines[-60:])
        if self.running:
            state = "running"
            if "kirilmagan" in text and "Kirish muvaffaqiyatli" not in text:
                state = "login"
        if "JOY BAND QILINDI" in text:
            state = "booked"
        elif "DRY-RUN muvaffaqiyatli" in text:
            state = "dry_ok"
        elif not self.running and lines:
            state = "stopped"
        return {"running": self.running, "state": state, "external": not self.running and self.profile_busy(), "checks": checks, "params": self.params,
                "started_at": self.started_at, "log": lines[-200:]}


runner = Runner()
trains_lock = threading.Lock()


def _defaults() -> dict:
    try:
        raw = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8")) or {}
    except Exception:
        raw = {}
    times = raw.get("target_times") or ["21:45", "00:20"]
    return {
        "from": raw.get("from", "Toshkent"),
        "to": raw.get("to", "Urganch"),
        "date": str(raw.get("date", "")),
        "passenger": raw.get("passenger_name", ""),
        "pax": pax_store.load_raw(),
        "times": ", ".join(times) if isinstance(times, list) else str(times),
        "car_types": _list(raw.get("car_types") or raw.get("car_type") or "PLASKARTLI", upper=True),
        "berths": _list(raw.get("berths")) or (["pastki"] if raw.get("prefer_lower", True) else ["pastki", "tepa"]),
    }


def _list(v, upper: bool = False) -> list[str]:
    items = v.split(",") if isinstance(v, str) else list(v or [])
    items = [str(x).strip() for x in items if str(x).strip()]
    return [x.upper() if upper else x.lower() for x in items]


@app.get("/")
def index():
    return render_template("index.html", d=_defaults(), stations=STATIONS,
                           today=dt.date.today().isoformat())


@app.post("/api/start")
def api_start():
    f = request.get_json(force=True) or {}
    params = {k: str(f.get(k, "")).strip() for k in ("from", "to", "date", "passenger", "times")}
    params["car_types"] = [c for c in ("PLASKARTLI", "KUPE") if c in (f.get("car_types") or [])]
    params["berths"] = [b for b in ("pastki", "tepa") if b in (f.get("berths") or [])]
    params["dry_run"] = bool(f.get("dry_run"))
    errors = []
    if not params["from"] or not params["to"]:
        errors.append("Yo'nalishni kiriting")
    if params["from"].lower() == params["to"].lower():
        errors.append("Qayerdan va Qayerga bir xil bo'lmasin")
    try:
        if dt.date.fromisoformat(params["date"]) < dt.date.today():
            errors.append("Sana o'tib ketgan")
    except ValueError:
        errors.append("Sanani tanlang")
    pax = f.get("pax") if isinstance(f.get("pax"), dict) else {}
    pax_given = not pax_store.is_empty(pax)
    if pax_given:
        errors += pax_store.validate(pax)
        if not params["passenger"]:
            params["passenger"] = f"{pax.get('firstname', '').strip()} {pax.get('lastname', '').strip()}".strip()
    if len(params["passenger"].split()) < 2:
        errors.append("Ism va familiyani kiriting")
    if params["times"] == "*":
        times = ["*"]
    else:
        times = re.findall(r"\d{1,2}:\d{2}", params["times"])
    if not times:
        errors.append("Kamida bitta reysni tanlang yoki jo'nash vaqtini kiriting (HH:MM)")
    params["times"] = ",".join(times)
    if not params["car_types"]:
        errors.append("Kamida bitta vagon turini belgilang")
    if not params["berths"]:
        errors.append("Kamida bitta o'rin turini belgilang")
    if errors:
        return jsonify(ok=False, error="; ".join(errors)), 400
    # Bot pasport ma'lumotini buyruq qatoridan emas, passenger.json (chmod 600) dan o'qiydi
    if pax_given:
        pax_store.save(pax)
    else:
        pax_store.clear()
    try:
        runner.start(params)
    except RuntimeError as e:
        return jsonify(ok=False, error=str(e)), 409
    return jsonify(ok=True)


@app.post("/api/trains")
def api_trains():
    """Yo'nalish va sana bo'yicha barcha reyslar (Chrome qisqa vaqtga ochiladi)."""
    f = request.get_json(force=True) or {}
    p = {k: str(f.get(k, "")).strip() for k in ("from", "to", "date")}
    try:
        dt.date.fromisoformat(p["date"])
    except ValueError:
        return jsonify(ok=False, error="Avval sanani tanlang"), 400
    if not p["from"] or not p["to"]:
        return jsonify(ok=False, error="Yo'nalishni kiriting"), 400
    if runner.running or runner.profile_busy():
        return jsonify(ok=False, error="Bot ishlayapti: reyslarni yuklash uchun avval uni to'xtating."), 409
    if not trains_lock.acquire(blocking=False):
        return jsonify(ok=False, error="Reyslar allaqachon yuklanmoqda"), 409
    try:
        cmd = [sys.executable, "-u", str(ROOT / "main.py"), "--list-trains",
               "--from", p["from"], "--to", p["to"], "--date", p["date"]]
        try:
            r = subprocess.run(cmd, cwd=ROOT, stdin=subprocess.DEVNULL, capture_output=True,
                               text=True, timeout=600)
        except subprocess.TimeoutExpired:
            return jsonify(ok=False, error="Vaqt tugadi (10 daqiqa): sayt javob bermadi yoki tizimga kirilmadi"), 504
        for line in r.stdout.splitlines():
            if line.startswith("TRAINS_JSON: "):
                return jsonify(ok=True, trains=json.loads(line[len("TRAINS_JSON: "):]))
        tail = [ln for ln in (r.stdout + r.stderr).splitlines() if ln.strip()][-3:]
        return jsonify(ok=False, error="Reyslarni yuklab bo'lmadi. " + " | ".join(tail)), 502
    finally:
        trains_lock.release()


@app.post("/api/stop")
def api_stop():
    runner.stop()
    return jsonify(ok=True)


@app.get("/api/status")
def api_status():
    return jsonify(runner.status())


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8765"))
    print(f"Panel: http://127.0.0.1:{port}")
    # Bitta jarayon (Runner holati xotirada), ko'p oqim. /api/trains 600 s gacha davom etishi mumkin.
    from waitress import serve

    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))  # systemd stop -> finally -> bot ham to'xtaydi
    try:
        serve(app, host="127.0.0.1", port=port, threads=8, channel_timeout=700)
    finally:
        runner.stop()
