"""Server va agent uchun umumiy protokol konstantalari.

Binary kadr: 10 baytlik header (big-endian) + JPEG baytlari.
    version(1) | kind(1) | device_id(4) | width(2) | height(2)
Agent device_id=0 yuboradi, server o'zinikini qo'yib ustozlarga uzatadi.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass

PROTOCOL_VERSION = 1
FRAME_HEADER = struct.Struct("!BBIHH")
FRAME_HEADER_SIZE = FRAME_HEADER.size  # 10
MAX_FRAME_BYTES = 900 * 1024   # agent kadri (1920px matnli ekran q80 4:4:4 ≈ 150–400 KB)

KIND_THUMB = 1
KIND_BIG = 2
KIND_SHARE = 3  # ustoz ekrani: ustoz brauzeri → server → agentlar (device_id=0)
MAX_SHARE_BYTES = 600 * 1024
AGENT_WS_MAX_SIZE = 1024 * 1024  # agent qabul qiladigan eng katta xabar (ulashish kadri + header)

# Rejimlar
MODE_IDLE = "idle"
MODE_THUMB = "thumb"
MODE_BIG = "big"
MODES = (MODE_IDLE, MODE_THUMB, MODE_BIG)

# Rejim parametrlari: (kenglik px, JPEG sifat, interval s). 2-bosqich o'lchovlari (docs/SCREEN_QUALITY.md):
# 1024px q60 → o'tkirlik 20%; 1920px q80 4:4:4 → 88%. Katta ko'rinish faqat ustoz ochgan BITTA noutbukdan keladi.
THUMB_WIDTH, THUMB_QUALITY, THUMB_INTERVAL = 480, 60, 2.5
BIG_WIDTH, BIG_QUALITY, BIG_INTERVAL = 1920, 80, 0.7
THUMB_SUBSAMPLING, BIG_SUBSAMPLING = 2, 0   # JPEG xromatik: 2 = 4:2:0 (kichik), 0 = 4:4:4 (rangli matn tiniq)
FORCE_REFRESH_S = 30.0

HEARTBEAT_S = 10.0
OFFLINE_AFTER_S = 30.0
RECONNECT_S = 5.0

# WebSocket yopilish kodlari
CLOSE_AUTH = 4401
CLOSE_REJECTED = 4403  # ustoz ro'yxatdan o'tish so'rovini rad etdi
CLOSE_TIMEOUT = 4408
CLOSE_REPLACED = 4409
CLOSE_RATE = 4429


@dataclass(frozen=True)
class FrameHeader:
    kind: int
    device_id: int
    width: int
    height: int


def pack_frame(kind: int, device_id: int, width: int, height: int, jpeg: bytes) -> bytes:
    return FRAME_HEADER.pack(PROTOCOL_VERSION, kind, device_id, width, height) + jpeg


def unpack_header(data: bytes) -> FrameHeader | None:
    """Headerni o'qiydi; noto'g'ri bo'lsa None."""
    if len(data) <= FRAME_HEADER_SIZE:
        return None
    version, kind, device_id, width, height = FRAME_HEADER.unpack_from(data)
    if version != PROTOCOL_VERSION or kind not in (KIND_THUMB, KIND_BIG, KIND_SHARE):
        return None
    return FrameHeader(kind, device_id, width, height)


def restamp(data: bytes, device_id: int) -> bytes:
    """Agentdan kelgan kadrga server tomonda device_id ni yozadi (JPEG qismi o'zgarmaydi)."""
    version, kind, _, width, height = FRAME_HEADER.unpack_from(data)
    return FRAME_HEADER.pack(version, kind, device_id, width, height) + data[FRAME_HEADER_SIZE:]
