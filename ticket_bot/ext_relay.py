"""Chrome kengaytmasi (chrome-extension/) orqali foydalanuvchining ASOSIY Chrome'ida bitta tabni boshqarish.

Playwright bu relay'ga oddiy CDP brauzeriga ulangandek ulanadi (ws://127.0.0.1:PORT/cdp).
Relay buyruqlarni kengaytmaga (ws://127.0.0.1:PORT/extension) uzatadi, kengaytma esa
chrome.debugger bilan faqat o'zi ochgan tabda bajaradi.

Xavfsizlik: faqat 127.0.0.1 da tinglaydi; /cdp ga Origin sarlavhasi bor ulanish (ya'ni
brauzerdagi biror veb-sahifa) qabul qilinmaydi; /extension ga faqat chrome-extension:// ulanadi.
"""
from __future__ import annotations

import asyncio
import itertools
import json
import logging
import os
import threading

from websockets.asyncio.server import ServerConnection, serve
from websockets.exceptions import ConnectionClosed
from websockets.http11 import Request

from .logger import log

logging.getLogger("websockets").setLevel(logging.WARNING)

PORT = int(os.environ.get("TICKET_BOT_EXT_PORT", "9333"))  # kengaytmadagi RELAY_URL bilan bir xil bo'lsin
_TAB_SESSION = "bot-tab"
_EXT_TIMEOUT = 60


class ExtensionRelay:
    def __init__(self, port: int = PORT):
        self.port = port
        self.cdp_url = f"ws://127.0.0.1:{port}/cdp"
        self._loop: asyncio.AbstractEventLoop | None = None
        self._ext: ServerConnection | None = None
        self._pw: ServerConnection | None = None
        self._pending: dict[int, asyncio.Future] = {}
        self._ids = itertools.count(1)
        self._target: dict | None = None
        self._ext_ready = threading.Event()
        self._started = threading.Event()
        self._error: Exception | None = None

    # ------------------------------------------------------------ ishga tushirish
    def start(self) -> bool:
        threading.Thread(target=self._run, name="ext-relay", daemon=True).start()
        self._started.wait(5)
        if self._error:
            log.debug("Kengaytma relay'i ishga tushmadi: %s", self._error)
            return False
        return True

    def wait_for_extension(self, timeout: float) -> bool:
        return self._ext_ready.wait(timeout)

    def _run(self):
        self._loop = asyncio.new_event_loop()
        try:
            self._loop.run_until_complete(self._serve())
        except Exception as e:  # port band va h.k.
            self._error = e
            self._started.set()

    async def _serve(self):
        async with serve(self._handler, "127.0.0.1", self.port, process_request=self._check,
                         max_size=None, ping_interval=None):
            self._started.set()
            await asyncio.Future()

    @staticmethod
    def _check(conn: ServerConnection, request: Request):
        origin = request.headers.get("Origin")
        if request.path == "/cdp" and origin is None:
            return None
        if request.path == "/extension" and origin and origin.startswith("chrome-extension://"):
            return None
        return conn.respond(403, "Forbidden\n")

    async def _handler(self, conn: ServerConnection):
        if conn.request.path == "/extension":
            await self._serve_extension(conn)
        else:
            await self._serve_playwright(conn)

    # ------------------------------------------------------------ kengaytma tomoni
    async def _serve_extension(self, conn: ServerConnection):
        if self._ext is not None:
            await self._ext.close()
        self._ext = conn
        self._ext_ready.set()
        log.debug("Chrome kengaytmasi ulandi.")
        try:
            async for raw in conn:
                msg = json.loads(raw)
                if "id" in msg:
                    fut = self._pending.pop(msg["id"], None)
                    if fut and not fut.done():
                        if msg.get("error"):
                            fut.set_exception(RuntimeError(msg["error"]))
                        else:
                            fut.set_result(msg.get("result") or {})
                elif msg.get("method") == "forwardCDPEvent":
                    p = msg["params"]
                    await self._to_pw({"method": p["method"], "params": p.get("params") or {},
                                       "sessionId": p.get("sessionId") or _TAB_SESSION})
                elif msg.get("method") == "detached":
                    await self._tab_gone()
        except ConnectionClosed:
            pass
        finally:
            if self._ext is conn:
                self._ext = None
                self._ext_ready.clear()
                for fut in self._pending.values():
                    if not fut.done():
                        fut.set_exception(RuntimeError("Chrome kengaytmasi uzildi"))
                self._pending.clear()
                await self._tab_gone()

    async def _ext_call(self, method: str, params: dict | None = None) -> dict:
        if self._ext is None:
            raise RuntimeError("Chrome kengaytmasi ulanmagan")
        mid = next(self._ids)
        fut = asyncio.get_running_loop().create_future()
        self._pending[mid] = fut
        await self._ext.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
        try:
            return await asyncio.wait_for(fut, _EXT_TIMEOUT)
        finally:
            self._pending.pop(mid, None)

    async def _tab_gone(self):
        """Tab yopildi yoki debugger uzildi: Playwright sahifani yopilgan deb bilsin."""
        if self._target is None:
            return
        target, self._target = self._target, None
        await self._to_pw({"method": "Target.detachedFromTarget",
                           "params": {"sessionId": _TAB_SESSION, "targetId": target["targetId"]}})

    # ------------------------------------------------------------ Playwright tomoni
    async def _serve_playwright(self, conn: ServerConnection):
        if self._pw is not None:
            await conn.close(1008, "Bitta ulanish ruxsat etilgan")
            return
        self._pw = conn
        try:
            async for raw in conn:
                asyncio.create_task(self._on_pw_message(json.loads(raw)))
        except ConnectionClosed:
            pass
        finally:
            self._pw = None

    async def _to_pw(self, msg: dict):
        if self._pw is not None:
            try:
                await self._pw.send(json.dumps(msg))
            except ConnectionClosed:
                pass

    async def _on_pw_message(self, msg: dict):
        sid = msg.get("sessionId")
        reply: dict = {"id": msg["id"]}
        if sid:
            reply["sessionId"] = sid
        try:
            reply["result"] = await self._cdp(msg["method"], msg.get("params") or {}, sid)
        except Exception as e:
            reply["error"] = {"code": -32000, "message": str(e)}
        await self._to_pw(reply)

    async def _cdp(self, method: str, params: dict, sid: str | None) -> dict:
        if not sid:  # brauzer darajasidagi buyruqlar: faqat bitta tabimiz bor deb ko'rsatamiz
            if method == "Browser.getVersion":
                return {"protocolVersion": "1.3", "product": "Chrome/Extension-Relay", "revision": "",
                        "userAgent": "", "jsVersion": ""}
            if method == "Browser.setDownloadBehavior":
                return {}
            if method == "Target.setAutoAttach":
                if self._target is None:
                    self._target = (await self._ext_call("attachToTab"))["targetInfo"]
                await self._to_pw({"method": "Target.attachedToTarget", "params": {
                    "sessionId": _TAB_SESSION, "targetInfo": {**self._target, "attached": True},
                    "waitingForDebugger": False}})
                return {}
            if method == "Target.getTargetInfo":
                return {"targetInfo": self._target or {}}
            if method == "Target.closeTarget":
                await self._ext_call("closeTab")
                return {"success": True}
            if method == "Target.createTarget":
                raise RuntimeError("Kengaytma rejimida faqat bitta tab bor (yangi tab ochib bo'lmaydi)")
        child = None if sid == _TAB_SESSION else sid
        return await self._ext_call("forwardCDPCommand", {"sessionId": child, "method": method, "params": params})
