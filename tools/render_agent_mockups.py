"""Agent oynalari dizaynini hujjat uchun rasmga chizish — faqat Pillow, ekran rasmga OLINMAYDI.

    python tools/render_agent_mockups.py [docs/screenshots]

Bloklash ekrani va belgi agent ishlatadigan aynan o'sha grafikadan (ui_tk._lock_background, ui_theme) yasaladi;
matnlar Segoe UI bilan chiziladi. "Ustoz ekrani" — sintetik slayd.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PIL import Image, ImageDraw, ImageFont  # noqa: E402

from agent import ui_theme as th  # noqa: E402
from agent.ui_share import SHARE_BG, fit  # noqa: E402
from agent.ui_tk import INDICATOR_TEXT, LOCK_NOTE, LOCK_SUBTITLE, LOCK_TITLE, _dot_image, _lock_background  # noqa: E402
from tools.preview_agent_ui import synthetic_slide  # noqa: E402

W, H, S = 1920, 1080, 1.0


def font(size_pt: float, bold: bool = False) -> ImageFont.FreeTypeFont:
    px = round(size_pt * 96 / 72)
    for name in (["segoeuib.ttf", "seguisb.ttf"] if bold else ["segoeui.ttf"]) + ["DejaVuSans.ttf"]:
        for base in ("C:/Windows/Fonts/", "/usr/share/fonts/truetype/dejavu/"):
            try:
                return ImageFont.truetype(base + name, px)
            except OSError:
                pass
    return ImageFont.load_default()


def center_text(d: ImageDraw.ImageDraw, x: int, y: int, text: str, f, fill: str) -> None:
    d.text((x, y), text, font=f, fill=fill, anchor="mm")


def indicator(connected: bool = True) -> Image.Image:
    f1, f2 = font(10, True), font(10)
    extra = "" if connected else "  ·  aloqa yo'q"
    tmp = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    w1 = tmp.textlength(INDICATOR_TEXT, font=f1)
    w2 = tmp.textlength(extra, font=f2) if extra else 0
    h, pad, dot = 34, 14, 10
    w = int(pad + dot + 9 + w1 + w2 + pad)
    img = th.rounded(w, h, h // 2, "#14171E", "#0B0D12", "#2C3242", 1)
    img.paste(_dot_image(dot, "#F04438", "#14171E", True), (pad, (h - dot) // 2))
    d = ImageDraw.Draw(img)
    d.text((pad + dot + 9, h // 2), INDICATOR_TEXT, font=f1, fill="#ECEEF2", anchor="lm")
    if extra:
        d.text((pad + dot + 9 + w1, h // 2), extra, font=f2, fill="#FDB022", anchor="lm")
    return img


def lock_screen(name: str = "Aliyev Vali") -> Image.Image:
    cx, cy = W // 2, int(H * 0.44)
    img = _lock_background(W, H, cx, cy, S)
    d = ImageDraw.Draw(img)
    L = th.LOCK
    center_text(d, cx, cy + 96, LOCK_TITLE, font(30, True), L["title"])
    center_text(d, cx, cy + 146, LOCK_SUBTITLE, font(15), L["text"])
    center_text(d, cx, cy + 176, LOCK_NOTE, font(12), L["muted"])
    label = f"{name}  ·  Sinf nazorat"
    f = font(10)
    pw = int(d.textlength(label, font=f)) + 32
    pill = th.rounded(pw, 34, 17, L["pill"], L["bg"], "#222B47", 1)
    py = H - 56
    img.paste(pill, (cx - pw // 2, py - 17))
    center_text(d, cx, py, label, f, L["text"])
    ind = indicator(True)
    img.paste(ind, (W - ind.width - 14, H - 48 - ind.height - 14))
    return img


def share_screen() -> Image.Image:
    img = Image.new("RGB", (W, H), th._rgb(SHARE_BG))
    slide = fit(synthetic_slide(), W, H)
    img.paste(slide, ((W - slide.width) // 2, (H - slide.height) // 2))
    d = ImageDraw.Draw(img)
    f = font(10, True)
    ph, ic = 32, 16
    pw = int(12 + ic + 8 + d.textlength("Ustoz ekrani", font=f) + 14)
    left, top = (W - pw) // 2, 14
    img.paste(th.rounded(pw, ph, ph // 2, "#151A24", SHARE_BG, "#2A3142", 1), (left, top))
    img.paste(th.icon("cast", ic, "#8EA2FF", "#151A24", 2.2), (left + 12, top + (ph - ic) // 2))
    d.text((left + 12 + ic + 8, top + ph // 2), "Ustoz ekrani", font=f, fill="#E6E9F0", anchor="lm")
    ind = indicator(True)
    img.paste(ind, (W - ind.width - 14, H - 48 - ind.height - 14))
    return img


def main() -> int:
    out = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "docs" / "screenshots"
    out.mkdir(parents=True, exist_ok=True)
    lock_screen().save(out / "agent-lock.png")
    share_screen().save(out / "agent-share.png")
    pad = Image.new("RGB", (indicator(False).width + 48, 34 * 2 + 72), (232, 234, 238))
    pad.paste(indicator(True), (24, 24))
    pad.paste(indicator(False), (24, 24 + 34 + 24))
    pad.save(out / "agent-indicator.png")
    print("tayyor:", out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
