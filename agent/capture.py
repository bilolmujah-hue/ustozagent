"""Ekran olish va JPEG ga aylantirish. Kadrlar faqat xotirada — diskka HECH QACHON yozilmaydi."""
from __future__ import annotations

import hashlib
import io
import threading

from PIL import Image

CHANGE_SIZE = (240, 135)  # o'zgarishni aniqlash nusxasi (~8×8 px katak — bitta harf o'zgarishi ham seziladi)


def change_key(img: Image.Image) -> str:
    """Kichraytirilgan kulrang tasvir xeshi. Ekran olish shovqinsiz (deterministik), shuning uchun kvantlanmaydi:
    eski 32×18/16-daraja varianti bitta harf o'zgarishini 96% holatda sezmasdi → ustoz 30 s eski ekranni ko'rardi."""
    small = img.convert("L").resize(CHANGE_SIZE, Image.BILINEAR, reducing_gap=2.0)
    return hashlib.blake2b(small.tobytes(), digest_size=12).hexdigest()


def encode(img: Image.Image, max_width: int, quality: int, subsampling: int | None = None) -> tuple[bytes, int, int]:
    """Kichraytirish: kuchli (≥2×, kartochka) — LANCZOS (matn chiziqlari saqlanadi); kuchsiz (2560→1920) — BILINEAR
    (ikki baravar tez, farq sezilmaydi). subsampling: 0 = 4:4:4, 2 = 4:2:0, None = Pillow standarti."""
    if img.width > max_width:
        h = max(1, round(img.height * max_width / img.width))
        method = Image.LANCZOS if img.width >= 2 * max_width else Image.BILINEAR
        img = img.resize((max_width, h), method, reducing_gap=2.0)
    if img.mode != "RGB":
        img = img.convert("RGB")
    buf = io.BytesIO()
    kw = {} if subsampling is None else {"subsampling": subsampling}
    img.save(buf, "JPEG", quality=quality, optimize=False, **kw)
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
