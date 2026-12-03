"""Alertlar: dedupe (bir xil alert 60 s ichida qayta yuborilmaydi) va yig'ish
(bir turdagi alertlar 1 daqiqada 5 tadan oshsa, qolganlari bitta xabarga yig'iladi)."""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Protocol

log = logging.getLogger(__name__)

LABELS = {
    "youtube": "YouTube", "roblox": "Roblox", "minecraft": "Minecraft", "steam": "Steam",
    "epic games": "Epic Games", "tiktok": "TikTok", "instagram": "Instagram", "telegram": "Telegram",
    "discord": "Discord", "facebook": "Facebook", "vk": "VK", "twitch": "Twitch", "netflix": "Netflix",
    ".io": ".io o'yini",
}


def pretty_label(match: str) -> str:
    m = (match or "").strip()
    return LABELS.get(m.lower(), m[:1].upper() + m[1:] if m else "Taqiqlangan ilova")


class Notifier(Protocol):
    # to — qabul qiluvchi Telegram ID lar (sinf egasi ustoz; admin sinflari uchun — bosh adminlar).
    # None — bosh adminlar (TEACHER_IDS).
    async def alert(self, text: str, device_id: int | None, to: list[int] | None = None) -> None: ...
    async def info(self, text: str, to: list[int] | None = None) -> None: ...
    # ixtiyoriy: async def enroll_request(self, device_id, name, platform, hm) -> None


class LogNotifier:
    """Bot tokeni yo'q bo'lganda (lokal) — faqat logga yozadi."""

    async def alert(self, text: str, device_id: int | None, to: list[int] | None = None) -> None:
        log.info("[ALERT] %s", text)

    async def info(self, text: str, to: list[int] | None = None) -> None:
        log.info("[INFO] %s", text)

    async def enroll_request(self, device_id: int, name: str, platform: str, hm: str) -> None:
        log.info("[ENROLL] %s ulanmoqchi (#%s) — panelda qabul qiling", name, device_id)


class AlertManager:
    def __init__(self, notifier: Notifier, clock=time.time, dedupe_s: float = 60,
                 burst_limit: int = 5, window_s: float = 60):
        self.notifier = notifier
        self.clock = clock
        self.dedupe_s, self.burst_limit, self.window_s = dedupe_s, burst_limit, window_s
        self.last_seen: dict[tuple, float] = {}
        self.windows: dict[str, list] = {}       # kind -> [boshlanish, soni]
        self.pending: dict[str, list[str]] = {}  # kind -> yig'ilgan matnlar
        self.targets: dict[str, list[int] | None] = {}  # kind -> qabul qiluvchilar (har ustozga alohida)
        self.tasks: set[asyncio.Task] = set()

    def accept(self, key: tuple) -> bool:
        """Dedupe: shu kalit 60 s ichida bo'lgan bo'lsa False."""
        now = self.clock()
        last = self.last_seen.get(key)
        if last is not None and now - last < self.dedupe_s:
            return False
        self.last_seen[key] = now
        if len(self.last_seen) > 2000:  # eski yozuvlarni tozalash
            self.last_seen = {k: t for k, t in self.last_seen.items() if now - t < self.dedupe_s}
        return True

    def submit(self, kind: str, text: str, device_id: int | None, to: list[int] | None = None) -> None:
        """kind har ustoz uchun alohida bo'lishi kerak (masalan "app:<room>") — yig'ish ustozlarni aralashtirmasin."""
        now = self.clock()
        win = self.windows.get(kind)
        if win is None or now - win[0] >= self.window_s:
            self._flush_kind(kind)
            win = self.windows[kind] = [now, 0]
        win[1] += 1
        self.targets[kind] = to
        if win[1] <= self.burst_limit:
            self.spawn(self.notifier.alert(text, device_id, to=to))
        else:
            self.pending.setdefault(kind, []).append(text)

    def flush(self, force: bool = False) -> None:
        now = self.clock()
        for kind in list(self.pending):
            win = self.windows.get(kind)
            if force or win is None or now - win[0] >= self.window_s:
                self._flush_kind(kind)

    def _flush_kind(self, kind: str) -> None:
        items = self.pending.pop(kind, None)
        if not items:
            return
        lines = "\n".join("• " + t.removeprefix("⚠️ ") for t in items[:30])
        more = f"\n… va yana {len(items) - 30} ta" if len(items) > 30 else ""
        self.spawn(self.notifier.info(f"⚠️ Oxirgi daqiqada yana {len(items)} ta ogohlantirish:\n{lines}{more}",
                                      to=self.targets.get(kind)))

    def reset(self) -> None:
        self.flush(force=True)
        self.last_seen.clear()
        self.windows.clear()

    def forget(self, device_ids) -> None:
        """Yangi dars: shu qurilmalarning dedupe yozuvlari o'chadi (boshqa ustozlarning darsiga tegmaydi)."""
        ids = set(device_ids)
        self.last_seen = {k: t for k, t in self.last_seen.items() if not (k and k[0] in ids)}

    def spawn(self, coro) -> None:
        task = asyncio.get_running_loop().create_task(self._safe(coro))
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)

    @staticmethod
    async def _safe(coro) -> None:
        try:
            await coro
        except Exception:
            log.exception("Telegram xabar yuborilmadi")

    async def drain(self, timeout: float = 10.0) -> None:
        """Navbatdagi yuborishlarni kutish (testlar va server to'xtashi). Cheksiz osilib qolmaydi."""
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        while self.tasks:
            left = deadline - loop.time()
            if left <= 0:
                log.warning("%d ta fon vazifasi tugamadi", len(self.tasks))
                return
            await asyncio.wait(list(self.tasks), timeout=min(left, 1.0))
