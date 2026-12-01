"""Ekran olish va JPEG ga aylantirish. Kadrlar faqat xotirada — diskka HECH QACHON yozilmaydi."""
from __future__ import annotations

import hashlib
import io
import threading

from PIL import Image

CHANGE_SIZE = (32, 18)  # o'zgarishni aniqlash uchun juda kichik nusxa


def change_key(img: Image.Image) -> str:
    """Kichraytirilgan, 16 darajaga kvantlangan kulrang tasvir xeshi.
    Mayda shovqin (masalan, piksel siljishi) xeshni o'zgartirmaydi."""
    small = img.convert("L").resize(CHANGE_SIZE, Image.BILINEAR)
    data = bytes(b >> 4 for b in small.tobytes())
    return hashlib.blake2b(data, digest_size=12).hexdigest()


def encode(img: Image.Image, max_width: int, quality: int) -> tuple[bytes, int, int]:
    if img.width > max_width:
        h = max(1, round(img.height * max_width / img.width))
        img = img.resize((max_width, h), Image.BILINEAR)
    if img.mode != "RGB":
        img = img.convert("RGB")
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=quality, optimize=False)
    return buf.getvalue(), img.width, img.height


class ScreenGrabber:
    """mss obyekti oqimga bog'liq, shuning uchun har oqimda o'zinikini yaratamiz."""

    def __init__(self):
        self._local = threading.local()

    def _sct(self):
        sct = getattr(self._local, "sct", None)
        if sct is None:
            import mss
            factory = getattr(mss, "MSS", None) or mss.mss
            sct = self._local.sct = factory()
        return sct

    def grab(self) -> Image.Image:
        sct = self._sct()
        mon = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]  # asosiy monitor
        shot = sct.grab(mon)
        return Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")

    def monitors(self) -> list[dict]:
        sct = self._sct()
        return [dict(m) for m in sct.monitors[1:]] or [dict(sct.monitors[0])]
