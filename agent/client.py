"""Agentning tarmoq qismi (platformaga bog'liq emas).

Asyncio oqimida ishlaydi. Platformaga bog'liq ishlar (ekran olish, bloklash oynasi, belgi)
`Platform` obyekti orqali chaqiriladi — simulyator shu klientni soxta platforma bilan ishlatadi.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Protocol

from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed, InvalidStatus

from shared.protocol import (
    AGENT_WS_MAX_SIZE, BIG_INTERVAL, BIG_QUALITY, BIG_WIDTH, CLOSE_AUTH, CLOSE_RATE, CLOSE_REJECTED, CLOSE_REPLACED,
    FORCE_REFRESH_S, FRAME_HEADER_SIZE, HEARTBEAT_S, KIND_BIG, KIND_SHARE, KIND_THUMB, MAX_FRAME_BYTES, MODE_BIG,
    MODE_IDLE, MODE_THUMB, MODES, RECONNECT_S, THUMB_INTERVAL, THUMB_QUALITY, THUMB_WIDTH, pack_frame, unpack_header,
    BIG_SUBSAMPLING, THUMB_SUBSAMPLING,
)

from .capture import change_key, encode
from .policy import AlertDeduper, check_background, check_foreground
from .config import ws_url

log = logging.getLogger("agent.client")

# Xavfsizlik (3-bosqich): serverdan HECH QANDAY xabar kelmasa (uzilish YOKI javobsiz "yarim ochiq" ulanish).
# Sog' ulanishda server har 10 s da hb_ack yuboradi, demak jimlik = aloqa yo'q.
SHARE_SILENCE_S = 20    # ustoz ekrani oynasi yopiladi (o'quvchi qora/qotgan ekranda qamalib qolmaydi)
OFFLINE_UNLOCK_S = 60   # dars rejimi tugaydi: bloklash ochiladi, belgi o'chadi
APPS_FOREGROUND_S = 2.0   # faol oyna tekshiruvi
APPS_BACKGROUND_S = 10.0  # fondagi jarayonlar tekshiruvi

KIND_PARAMS = {
    KIND_THUMB: (THUMB_WIDTH, THUMB_QUALITY, THUMB_INTERVAL, THUMB_SUBSAMPLING),
    KIND_BIG: (BIG_WIDTH, BIG_QUALITY, BIG_INTERVAL, BIG_SUBSAMPLING),
}


class AuthFailed(Exception):
    """Token yaroqsiz, qurilma o'chirilgan (revoke) yoki ustoz so'rovni rad etgan."""

    def __init__(self, reason: str = "revoked"):
        super().__init__(reason)
        self.reason = reason  # "revoked" | "rejected"


class Platform(Protocol):
    def grab(self):  # -> PIL.Image (ishchi oqimda chaqiriladi)
        ...

    def apply_lock(self, locked: bool) -> None: ...
    def set_lesson(self, active: bool) -> None: ...
    def set_connected(self, connected: bool) -> None: ...
    def set_name(self, name: str) -> None: ...
    def on_auth_failed(self, reason: str = "revoked") -> None: ...

    # Ixtiyoriy (ilova nazorati, ishchi oqimda chaqiriladi):
    #   foreground() -> (sarlavha, jarayon) | None
    #   background() -> (jarayon nomlari, ko'rinib turgan oyna sarlavhalari)
    # Ixtiyoriy (ustoz ekrani, tarmoq oqimidan; tez qaytishi kerak):
    #   set_share(active: bool) -> None
    #   share_frame(jpeg: bytes) -> None
    #   set_share_shown_callback(cb) -> None   — birinchi kadr ekranda ko'ringanda cb() (istalgan oqimdan)


_NOISE_WINDOWS = {"program manager", "settings", "sozlamalar", "microsoft text input application",
                  "windows input experience", "nvidia geforce overlay", "start", "search"}


def visible_windows(titles: list[str], limit: int = 12) -> list[str]:
    """Ochiq oynalar ro'yxati (ustoz katta ko'rinishda ko'radi): tizim oynalari, takrorlar olib tashlanadi."""
    out: list[str] = []
    for t in titles:
        t = " ".join(str(t).split())[:120]
        if t and t.lower() not in _NOISE_WINDOWS and t not in out:
            out.append(t)
    return out[:limit]


class AgentClient:
    def __init__(self, server: str, device_id: int, token: str, platform: Platform,
                 version: str = "0", platform_name: str = "windows", clock=time.monotonic):
        self.url = ws_url(server)
        self.device_id, self.token = device_id, token
        self.platform = platform
        self.version, self.platform_name = version, platform_name
        self.clock = clock
        self.mode = MODE_IDLE
        self.lesson_active = False
        self.lesson_deadline: float | None = None
        self.locked = False
        self.policy: dict = {"mode": "blocklist", "blocklist": [], "whitelist": []}
        self.connected = False
        self.pending = False  # ustoz tasdig'ini kutmoqda — dars/lock/rejim buyruqlari qabul qilinmaydi
        self.share_active = False  # ustoz ekrani ko'rsatilmoqda
        self.share_frames = 0
        self.disconnected_since: float | None = clock()
        self.last_rx = clock()  # serverdan oxirgi xabar (matn yoki kadr) kelgan payt
        self.frames_sent = 0
        self.alerts_sent = 0
        self.apps_interval = (APPS_FOREGROUND_S, APPS_BACKGROUND_S)
        self._deduper = AlertDeduper(clock=clock)
        self._activity_sent: tuple | None = None    # ustozga oxirgi yuborilgan faol oyna (faqat dars vaqtida)
        self._windows_sent: list[str] | None = None
        self._ws = None
        self._wake: asyncio.Event | None = None
        self._stop: asyncio.Event | None = None
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="capture")
        self._apps_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="apps")
        self._loop: asyncio.AbstractEventLoop | None = None
        self._share_shown = False
        setter = getattr(platform, "set_share_shown_callback", None)
        if setter:
            setter(self.report_share_shown)

    # ------------------------------------------------------------ hayot sikli
    async def run_forever(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._wake, self._stop = asyncio.Event(), asyncio.Event()
        safety = asyncio.create_task(self._safety_loop())
        apps = asyncio.create_task(self._apps_loop())
        try:
            while not self._stop.is_set():
                delay = RECONNECT_S
                try:
                    code = await self._session()
                except AuthFailed as e:
                    log.warning("auth rad etildi (%s) — qurilma qayta ro'yxatdan o'tishi kerak", e.reason)
                    self._on_disconnected()
                    self._set_lesson(False)
                    self.platform.on_auth_failed(e.reason)
                    return
                except ConnectionClosed as e:
                    code = e.rcvd.code if e.rcvd else None
                except (OSError, InvalidStatus, asyncio.TimeoutError) as e:
                    log.info("serverga ulanib bo'lmadi: %s", e)
                    code = None
                except Exception:
                    log.exception("kutilmagan xato")
                    code = None
                if code is not None:
                    log.info("ulanish yopildi: %s", code)
                if code == CLOSE_RATE:
                    delay = 60
                elif code == CLOSE_REPLACED:
                    delay = 30  # shu qurilmada boshqa agent nusxasi ishlayapti
                self._on_disconnected()
                with contextlib.suppress(asyncio.TimeoutError):
                    await asyncio.wait_for(self._stop.wait(), delay)
        finally:
            safety.cancel()
            apps.cancel()
            self._executor.shutdown(wait=False)
            self._apps_executor.shutdown(wait=False)

    def stop(self) -> None:
        if self._stop:
            self._stop.set()
        if self._ws:
            asyncio.ensure_future(self._ws.close())

    async def _session(self) -> int | None:
        """Bitta ulanish. Yopilish kodini qaytaradi (4401 bo'lsa AuthFailed)."""
        async with connect(self.url, compression=None, max_size=AGENT_WS_MAX_SIZE, open_timeout=15,
                           ping_interval=20, ping_timeout=20, close_timeout=5) as ws:
            self._ws = ws
            await ws.send(json.dumps({"type": "hello", "device_id": self.device_id, "token": self.token,
                                      "version": self.version, "platform": self.platform_name}))
            try:
                first = json.loads(await asyncio.wait_for(ws.recv(), 15))
            except ConnectionClosed as e:
                if e.rcvd and e.rcvd.code == CLOSE_AUTH:
                    raise AuthFailed() from e
                if e.rcvd and e.rcvd.code == CLOSE_REJECTED:
                    raise AuthFailed("rejected") from e
                raise
            if first.get("type") != "welcome":
                raise ConnectionError(f"kutilmagan javob: {first.get('type')}")
            self.connected = True
            self.disconnected_since = None
            self.last_rx = self.clock()
            self._activity_sent = self._windows_sent = None  # qayta ulanganda ustoz paneli yangilansin
            self.platform.set_connected(True)
            log.info("ulandi: %s", first.get("name"))
            self._apply_welcome(first)
            tasks = [asyncio.create_task(c) for c in (self._reader(ws), self._heartbeat(ws), self._capture_loop(ws))]
            try:
                done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
                for t in done:
                    exc = t.exception()
                    if exc and not isinstance(exc, ConnectionClosed):
                        log.error("sessiya vazifasi xatosi: %r", exc)
            finally:
                for t in tasks:
                    t.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
                self._ws = None
        if ws.close_code == CLOSE_AUTH:
            raise AuthFailed()
        if ws.close_code == CLOSE_REJECTED:
            raise AuthFailed("rejected")
        return ws.close_code

    def _on_disconnected(self) -> None:
        self._set_share(False)  # aloqa yo'q — o'quvchi ustoz ekrani oynasida qamalib qolmasin
        if self.connected:
            self.connected = False
            self.disconnected_since = self.clock()
            self.platform.set_connected(False)

    # ------------------------------------------------------------ kiruvchi xabarlar
    def _apply_welcome(self, msg: dict) -> None:
        if msg.get("name"):
            self.platform.set_name(msg["name"])
        self.pending = bool(msg.get("pending"))
        if self.pending:
            log.info("ustoz tasdig'i kutilmoqda")
            self._set_lesson(False)
            return
        self._apply_policy(msg.get("policy") or {})
        self._apply_lesson(msg.get("lesson") or {})
        self._set_mode(msg.get("mode", MODE_IDLE))
        self._set_lock(bool(msg.get("locked")))

    async def _reader(self, ws) -> None:
        async for raw in ws:
            self.last_rx = self.clock()
            if isinstance(raw, bytes):
                self._on_binary(raw)
                continue
            try:
                msg = json.loads(raw)
            except ValueError:
                continue
            kind = msg.get("type")
            if kind == "approved":
                log.info("ustoz qabul qildi")
                self._apply_welcome(msg)
                continue
            if self.pending:
                continue  # tasdiqlanmaguncha hech qanday buyruq bajarilmaydi
            if kind == "lesson":
                self._apply_lesson(msg)
            elif kind == "mode":
                self._set_mode(msg.get("mode"))
            elif kind == "lock":
                self._set_lock(bool(msg.get("locked")))
                await self._send_json({"type": "status", "locked": self.locked})
            elif kind == "policy":
                self._apply_policy(msg)
            elif kind == "name":
                self.platform.set_name(str(msg.get("name") or ""))
            elif kind == "share":
                self._set_share(bool(msg.get("active")))
                await self._send_json({"type": "share_status", "showing": self.share_active})

    def _apply_lesson(self, msg: dict) -> None:
        active = bool(msg.get("active"))
        remaining = msg.get("remaining_s")
        self.lesson_deadline = self.clock() + float(remaining) if active and remaining is not None else None
        self._set_lesson(active)

    def _set_lesson(self, active: bool) -> None:
        changed = active != self.lesson_active
        self.lesson_active = active
        if not active:
            self._set_share(False)
            self._set_lock(False)
            self.mode = MODE_IDLE
        if changed:
            self._deduper.reset()  # yangi dars — alertlar qaytadan
            self._activity_sent = self._windows_sent = None
            self.platform.set_lesson(active)
        self._poke()

    def _set_share(self, active: bool) -> None:
        """Ustoz ekrani oynasi. Faqat dars vaqtida va ulanganda; aks holda darhol yopiladi."""
        if active and (not self.lesson_active or self.pending):
            active = False
        if active == self.share_active:
            return
        self.share_active = active
        self._share_shown = False
        log.info("ustoz ekrani: %s", "ko'rsatilmoqda" if active else "yopildi")
        fn = getattr(self.platform, "set_share", None)
        if fn:
            fn(active)

    def report_share_shown(self) -> None:
        """UI oqimidan: ustoz ekranining birinchi kadri ko'rsatildi → server kechikishni hisoblaydi."""
        loop = self._loop
        if loop is None or loop.is_closed():
            return

        def send() -> None:
            if self.share_active and not self._share_shown and self._ws:
                self._share_shown = True
                asyncio.ensure_future(self._send_json({"type": "share_status", "showing": True, "shown": True}))
        try:
            loop.call_soon_threadsafe(send)
        except RuntimeError:
            pass

    def _on_binary(self, data: bytes) -> None:
        if not self.share_active or len(data) > AGENT_WS_MAX_SIZE:
            return
        hdr = unpack_header(data)
        if hdr is None or hdr.kind != KIND_SHARE:
            return
        self.share_frames += 1
        fn = getattr(self.platform, "share_frame", None)
        if fn:
            fn(data[FRAME_HEADER_SIZE:])  # faqat xotirada; diskka yozilmaydi

    def _set_mode(self, mode) -> None:
        if mode in MODES and mode != self.mode:
            self.mode = mode
            self._poke()

    def _set_lock(self, locked: bool) -> None:
        if locked and not self.lesson_active:
            locked = False  # dars tashqarisida bloklanmaydi
        if locked != self.locked:
            self.locked = locked
            self.platform.apply_lock(locked)

    def _apply_policy(self, msg: dict) -> None:
        self.policy = {
            "mode": msg.get("mode", "blocklist"),
            "blocklist": list(msg.get("blocklist") or []),
            "whitelist": list(msg.get("whitelist") or []),
        }

    def _poke(self) -> None:
        if self._wake:
            self._wake.set()

    # ------------------------------------------------------------ chiquvchi
    async def _send_json(self, msg: dict) -> None:
        if self._ws:
            await self._ws.send(json.dumps(msg, ensure_ascii=False))

    async def _heartbeat(self, ws) -> None:
        while True:
            await ws.send('{"type":"hb"}')
            await asyncio.sleep(HEARTBEAT_S)

    async def _capture_loop(self, ws) -> None:
        """Rejimga qarab kadr yuboradi. Rejim o'zgarsa darhol bitta kadr (force)."""
        loop = asyncio.get_running_loop()
        last_key: dict[int, str | None] = {KIND_THUMB: None, KIND_BIG: None}
        last_sent = {KIND_THUMB: 0.0, KIND_BIG: 0.0}
        next_at = {KIND_THUMB: 0.0, KIND_BIG: 0.0}
        prev_state = None
        while True:
            state = (self.lesson_active, self.mode)
            if state != prev_state:  # rejim o'zgardi → darhol yuborish
                prev_state = state
                next_at = {KIND_THUMB: 0.0, KIND_BIG: 0.0}
                last_key = {KIND_THUMB: None, KIND_BIG: None}
            if not self.lesson_active or self.mode == MODE_IDLE:
                self._wake.clear()
                await self._wake.wait()
                continue
            kinds = [KIND_THUMB] + ([KIND_BIG] if self.mode == MODE_BIG else [])
            now = self.clock()
            due = [k for k in kinds if now >= next_at[k]]
            if due:
                keys_snapshot = dict(last_key)
                force = {k for k in due if now - last_sent[k] >= FORCE_REFRESH_S}
                try:
                    key, frames = await loop.run_in_executor(
                        self._executor, self._produce, due, keys_snapshot, force)
                except Exception:
                    log.exception("ekran olinmadi")
                    key, frames = None, []
                # await paytida rejim o'zgargan bo'lsa — eski kadrni yubormaymiz
                if (self.lesson_active, self.mode) == state:
                    for kind, data in frames:
                        await ws.send(data)
                        self.frames_sent += 1
                        last_key[kind] = key
                        last_sent[kind] = self.clock()
                for k in due:
                    next_at[k] = now + KIND_PARAMS[k][2]
            if (self.lesson_active, self.mode) != state:
                continue
            sleep_for = max(0.05, min(next_at[k] for k in kinds) - self.clock())
            self._wake.clear()
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(self._wake.wait(), sleep_for)

    def _produce(self, due: list[int], last_key: dict, force: set[int]):
        """Ishchi oqimda: ekran olish → xesh → (o'zgargan bo'lsa) JPEG. Hech narsa diskka yozilmaydi."""
        img = self.platform.grab()
        key = change_key(img)
        frames = []
        for kind in due:
            if key == last_key.get(kind) and kind not in force:
                continue
            width, quality, _, sub = KIND_PARAMS[kind]
            jpeg, w, h = encode(img, width, quality, sub)
            while len(jpeg) > MAX_FRAME_BYTES - 64 and quality > 20:  # juda murakkab ekran: sifat bosqichma-bosqich
                quality -= 15
                jpeg, w, h = encode(img, width, quality, sub)
            frames.append((kind, pack_frame(kind, 0, w, h, jpeg)))
        return key, frames

    # ------------------------------------------------------------ ilova nazorati
    async def _apps_loop(self) -> None:
        """Dars vaqtida: har 2 s faol oyna, har 10 s fondagi jarayonlar. Alertlar 60 s dedupe bilan."""
        fg = getattr(self.platform, "foreground", None)
        bg = getattr(self.platform, "background", None)
        if fg is None and bg is None:
            return
        loop = asyncio.get_running_loop()
        next_bg = 0.0
        while True:
            fg_s, bg_s = self.apps_interval
            await asyncio.sleep(fg_s)
            if not self.lesson_active or not self.connected:
                next_bg = 0.0
                continue
            policy = self.policy
            alerts = []
            activity: dict = {}
            try:
                if fg is not None:
                    cur = await loop.run_in_executor(self._apps_executor, fg)
                    if cur:
                        a = check_foreground(policy, *cur)
                        if a:
                            alerts.append(a)
                        if cur != self._activity_sent:
                            activity.update(app=cur[1][:60], title=cur[0][:160])
                            self._activity_sent = cur
                now = self.clock()
                if bg is not None and now >= next_bg:
                    next_bg = now + bg_s
                    procs, titles = await loop.run_in_executor(self._apps_executor, bg)
                    alerts.extend(check_background(policy, procs, titles))
                    windows = visible_windows(titles)
                    if windows != self._windows_sent:
                        activity["windows"] = windows
                        self._windows_sent = windows
            except Exception:
                log.exception("ilovalarni tekshirib bo'lmadi")
            if activity and self.lesson_active and self.connected:
                # faol oyna sarlavhasi va ochiq oynalar — faqat dars vaqtida, faqat o'zgarganda
                with contextlib.suppress(Exception):
                    await self._send_json({"type": "activity", **activity})
            for a in alerts:
                if not self.lesson_active or not self.connected:
                    break
                if not self._deduper.accept(a):
                    continue
                try:
                    await self._send_json(a.message())
                    self.alerts_sent += 1
                    log.info("alert: %s %s (%s)", a.kind, a.match, a.process or a.title[:40])
                except Exception:
                    log.info("alert yuborilmadi (aloqa yo'q): %s", a.match)

    # ------------------------------------------------------------ xavfsizlik
    async def _safety_loop(self) -> None:
        """Har soniya: dars muddati, serverdan jimlik — o'quvchi hech qachon qulflangan holda qolib ketmaydi."""
        while True:
            await asyncio.sleep(1)
            self.safety_check()

    def safety_check(self) -> None:
        now = self.clock()
        if self.lesson_active and self.lesson_deadline is not None and now >= self.lesson_deadline:
            log.info("dars muddati tugadi (lokal) — ochilmoqda")
            self._set_lesson(False)
        silent = now - self.last_rx
        if self.share_active and silent > SHARE_SILENCE_S:
            log.info("serverdan %.0f s xabar yo'q — ustoz ekrani yopildi", silent)
            self._set_share(False)
        if self.lesson_active and silent > OFFLINE_UNLOCK_S:
            log.info("serverdan %.0f s xabar yo'q — xavfsizlik uchun ochilmoqda", silent)
            self._set_lesson(False)
            ws = self._ws
            if ws is not None:  # "yarim ochiq" ulanish: uzib, qaytadan ulanamiz
                with contextlib.suppress(Exception):
                    asyncio.ensure_future(ws.close())
