"""WebSocket ulanishga navbat orqali yozish.

Hub hech qachon tarmoqni kutmaydi: send_* darhol navbatga qo'yadi, alohida writer vazifasi yuboradi.
Sekin ustoz/agent hammani sekinlashtirmasligi uchun kadrlar navbati cheklangan (ortig'i tashlanadi),
boshqaruv JSON xabarlari esa tashlanmaydi.
"""
from __future__ import annotations

import asyncio
import json
import logging
from typing import Protocol

log = logging.getLogger(__name__)


class Peer(Protocol):
    closed: bool

    def send_json(self, msg: dict) -> None: ...
    def send_frame(self, data: bytes) -> bool: ...
    def send_big(self, data: bytes) -> None: ...
    def send_share(self, data: bytes) -> None: ...
    def close(self, code: int = 1000, reason: str = "") -> None: ...


class WsPeer:
    MAX_PENDING_FRAMES = 48  # ~2 to'liq grid (22 karta) — ulanishdagi boshlang'ich to'plam uchun

    def __init__(self, ws):
        self.ws = ws
        self.queue: asyncio.Queue = asyncio.Queue()
        self.pending_frames = 0
        self.closed = False
        self.dropped_frames = 0
        self._share: bytes | None = None  # ustoz ekrani: faqat eng oxirgi kadr kutadi (sekin ulanishda eskisi tashlanadi)
        self._big: bytes | None = None    # katta ko'rinish (1920px, 150–400 KB): ham faqat eng oxirgisi — kechikish o'smaydi

    def send_json(self, msg: dict) -> None:
        if not self.closed:
            self.queue.put_nowait(("json", json.dumps(msg, ensure_ascii=False)))

    def send_frame(self, data: bytes) -> bool:
        if self.closed or self.pending_frames >= self.MAX_PENDING_FRAMES:
            self.dropped_frames += 1
            return False
        self.pending_frames += 1
        self.queue.put_nowait(("bin", data))
        return True

    def send_big(self, data: bytes) -> None:
        if self.closed:
            return
        if self._big is not None:
            self.dropped_frames += 1
        else:
            self.queue.put_nowait(("big",))
        self._big = data

    def send_share(self, data: bytes) -> None:
        if self.closed:
            return
        if self._share is not None:
            self.dropped_frames += 1  # hali yuborilmagan eski kadr — yangisi bilan almashtiriladi
        else:
            self.queue.put_nowait(("share",))
        self._share = data

    def close(self, code: int = 1000, reason: str = "") -> None:
        if not self.closed:
            self.closed = True
            self.queue.put_nowait(("close", code, reason))

    async def writer(self) -> None:
        try:
            while True:
                item = await self.queue.get()
                if item[0] == "json":
                    await self.ws.send_text(item[1])
                elif item[0] == "bin":
                    self.pending_frames -= 1
                    await self.ws.send_bytes(item[1])
                elif item[0] == "big":
                    data, self._big = self._big, None
                    if data is not None:
                        await self.ws.send_bytes(data)
                elif item[0] == "share":
                    data, self._share = self._share, None
                    if data is not None:
                        await self.ws.send_bytes(data)
                else:
                    try:
                        await self.ws.close(code=item[1], reason=item[2])
                    except Exception:  # allaqachon yopilgan bo'lishi mumkin
                        pass
                    return
        except asyncio.CancelledError:
            raise
        except Exception as e:  # ulanish uzilgan
            log.debug("writer to'xtadi: %s", e)
            self.closed = True
