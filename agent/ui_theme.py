"""Agent oynalari uchun dizayn tizimi (panel bilan bir xil ranglar) va tiniq grafika.

Tk Canvas chiziqlarni silliqlamaydi (anti-aliasing yo'q), shuning uchun ikonlar va yumaloq shakllar
Pillow'da 4 barobar katta chizilib kichraytiriladi — 4K/retina ekranlarda ham tiniq.
Bu yerda faqat interfeys grafikasi chiziladi; ekran rasmlari bilan aloqasi yo'q.
"""
from __future__ import annotations

import sys

from PIL import Image, ImageDraw

SS = 4  # supersampling

FONT = "Segoe UI Variable Text" if sys.platform == "win32" else "Helvetica"
FONT_DISPLAY = "Segoe UI Variable Display" if sys.platform == "win32" else "Helvetica"
FONT_FALLBACK = "Segoe UI"

# Panel (panel/app.css) bilan bir xil palitra
LIGHT = {
    "bg": "#F6F7F9", "surface": "#FFFFFF", "border": "#E3E6EB", "border_strong": "#C9CED6",
    "text": "#0E1116", "muted": "#5A6372", "accent": "#4361EE", "accent_hover": "#3651D4",
    "accent_text": "#FFFFFF", "danger": "#D92D20", "success": "#12A150", "warn": "#B54708",
    "accent_soft": "#EEF1FD",
}
DARK = {
    "bg": "#0B0D12", "surface": "#13161D", "surface2": "#1A1E27", "border": "#272C37",
    "text": "#ECEEF2", "muted": "#9AA3B2", "accent": "#4361EE", "accent_soft": "#1C2340",
    "accent_text": "#FFFFFF", "danger": "#F04438", "success": "#32D583", "warn": "#FDB022",
}
# Bloklash ekrani: tinch, qo'rqitmaydigan (qizil emas) — chuqur ko'k-kulrang
LOCK = {"bg": "#0E1320", "glow": "#16203A", "ring": "#2A3760", "icon": "#8EA2FF",
        "title": "#F2F4F8", "text": "#AEB6C6", "muted": "#6F7A90", "pill": "#18203A"}


def font_family(root) -> tuple[str, str]:
    """O'rnatilgan shriftlardan eng yaxshisi (Windows 11: Segoe UI Variable, aks holda Segoe UI)."""
    try:
        import tkinter.font as tkfont
        fams = set(tkfont.families(root))
    except Exception:
        return FONT_FALLBACK, FONT_FALLBACK
    text = FONT if FONT in fams else FONT_FALLBACK
    display = FONT_DISPLAY if FONT_DISPLAY in fams else text
    return text, display


def ui_scale(root) -> float:
    """96 DPI = 1.0. Jarayon DPI-aware, shuning uchun piksel o'lchamlar qo'lda kattalashtiriladi."""
    try:
        return max(1.0, float(root.winfo_fpixels("1i")) / 96.0)
    except Exception:
        return 1.0


def _rgb(color: str) -> tuple[int, int, int]:
    color = color.lstrip("#")
    return tuple(int(color[i:i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]


def rounded(w: int, h: int, r: int, fill: str, bg: str, outline: str | None = None, width: int = 0) -> Image.Image:
    """Yumaloq to'rtburchak (fonga birlashtirilgan RGB — Tk alfa kanalga muhtoj emas)."""
    img = Image.new("RGB", (w * SS, h * SS), _rgb(bg))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([0, 0, w * SS - 1, h * SS - 1], radius=r * SS, fill=_rgb(fill),
                        outline=_rgb(outline) if outline else None, width=width * SS)
    return img.resize((w, h), Image.LANCZOS)


def circle(size: int, fill: str, bg: str) -> Image.Image:
    img = Image.new("RGB", (size * SS, size * SS), _rgb(bg))
    ImageDraw.Draw(img).ellipse([0, 0, size * SS - 1, size * SS - 1], fill=_rgb(fill))
    return img.resize((size, size), Image.LANCZOS)


def icon(name: str, size: int, color: str, bg: str, stroke: float = 2.0) -> Image.Image:
    """24×24 koordinatalarda chizilgan chiziqli ikonlar (Lucide uslubi)."""
    k = size * SS / 24.0
    img = Image.new("RGB", (size * SS, size * SS), _rgb(bg))
    d = ImageDraw.Draw(img)
    c = _rgb(color)
    w = max(1, round(stroke * k))

    def P(*pts):
        return [(x * k, y * k) for x, y in pts]

    def line(*pts):
        d.line(P(*pts), fill=c, width=w, joint="curve")
        for x, y in (pts[0], pts[-1]):  # yumaloq uchlar
            d.ellipse([x * k - w / 2, y * k - w / 2, x * k + w / 2, y * k + w / 2], fill=c)

    def rrect(x0, y0, x1, y1, r):
        d.rounded_rectangle([x0 * k, y0 * k, x1 * k, y1 * k], radius=r * k, outline=c, width=w)

    if name == "lock":
        rrect(4, 11, 20, 21, 2.5)
        d.arc([7 * k, 3 * k, 17 * k, 15 * k], 180, 360, fill=c, width=w)
        line((7, 9), (7, 11))
        line((17, 9), (17, 11))
        d.ellipse([10.6 * k, 14.6 * k, 13.4 * k, 17.4 * k], fill=c)
    elif name == "monitor":
        rrect(2, 3, 22, 17, 2.5)
        line((8, 21), (16, 21))
        line((12, 17), (12, 21))
    elif name == "cast":  # ekran ulashish
        rrect(2, 3, 22, 17, 2.5)
        line((8, 21), (16, 21))
        line((12, 17), (12, 21))
        line((12, 13), (12, 7))
        line((9, 10), (12, 7), (15, 10))
    elif name == "check":
        line((5, 12.5), (10, 17.5), (19, 7.5))
    elif name == "user":
        d.ellipse([8 * k, 3 * k, 16 * k, 11 * k], outline=c, width=w)
        d.arc([4 * k, 13 * k, 20 * k, 29 * k], 180, 360, fill=c, width=w)
    elif name == "key":
        d.ellipse([3 * k, 9 * k, 11 * k, 17 * k], outline=c, width=w)
        line((11, 13), (21, 13))
        line((18, 13), (18, 16))
        line((15, 13), (15, 15.5))
    elif name == "shield":
        d.line(P((12, 2.5), (20, 5.5), (20, 11), (12, 21.5), (4, 11), (4, 5.5), (12, 2.5)),
               fill=c, width=w, joint="curve")
    elif name == "dot":
        d.ellipse([6 * k, 6 * k, 18 * k, 18 * k], fill=c)
    else:
        raise ValueError(name)
    return img.resize((size, size), Image.LANCZOS)


def logo(size: int, bg: str, accent: str = LIGHT["accent"]) -> Image.Image:
    """Ilova belgisi: urg'u rangli yumaloq kvadrat ichida monitor."""
    base = rounded(size, size, max(4, size // 4), accent, bg)
    pad = size // 5
    ic = icon("monitor", size - 2 * pad, "#FFFFFF", accent, stroke=2.2)
    base.paste(ic, (pad, pad))
    return base
