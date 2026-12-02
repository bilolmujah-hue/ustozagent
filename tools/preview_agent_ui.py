"""Agent oynalarini serversiz ko'rish (dizayn tekshiruvi).

    python tools/preview_agent_ui.py enroll|pending|error|lock|indicator|share [--seconds 5]

Ekran rasmga olinmaydi (loyiha qoidasi). Hujjat uchun rasmlar: tools/render_agent_mockups.py (faqat Pillow).
"Ustoz ekrani" oynasi sintetik slayd bilan ko'rsatiladi. Bloklash/ulashish oynasidan chiqish: --seconds.
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PIL import Image, ImageDraw  # noqa: E402

from agent.main import set_dpi_aware  # noqa: E402


def synthetic_slide(w: int = 1600, h: int = 900) -> Image.Image:
    img = Image.new("RGB", (w, h), (250, 250, 252))
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, w, 70], fill=(67, 97, 238))
    d.text((40, 25), "Informatika: Python asoslari — 3-dars", fill="white")
    for i, line in enumerate(["for i in range(10):", "    print(i * i)", "", "# natija: 0 1 4 9 16 ..."]):
        d.text((80, 160 + i * 48), line, fill=(30, 30, 40))
    d.rounded_rectangle([w - 560, 150, w - 80, 620], 24, fill=(238, 241, 253))
    d.text((w - 520, 190), "Vazifa: 1 dan 100 gacha juft sonlar", fill=(40, 40, 60))
    return img


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("what", choices=["enroll", "pending", "error", "lock", "indicator", "share", "share-lock"])
    ap.add_argument("--seconds", type=float, default=8, help="shuncha soniyadan keyin yopish (standart 8)")
    args = ap.parse_args()
    set_dpi_aware()
    from agent.ui_tk import TkUI

    ui = TkUI(monitors=lambda: [])
    ui.name = "Aliyev Vali"

    if args.what in ("enroll", "pending", "error"):
        def submit(server, name, code):
            time.sleep(0.4)
            if args.what == "error":
                raise RuntimeError("Serverga ulanib bo'lmadi. Internetni tekshiring")
            return {"device_id": 1, "token": "x", "name": name, "status": "pending"}
        ui.show_enroll("https://example", ask_server=False, submit=submit, on_success=lambda r, s: None)
        if args.what in ("pending", "error"):
            ui.enroll_window.name_var.set("Aliyev Vali")
            ui.root.after(300, ui.enroll_window._go)
    elif args.what == "lock":
        ui._set_lesson(True)
        ui._apply_lock(True)
    elif args.what == "indicator":
        ui._set_lesson(True)
        ui._set_connected(True)
    elif args.what in ("share", "share-lock"):
        ui._set_lesson(True)
        ui._set_connected(True)
        ui._set_share(True)
        import io
        buf = io.BytesIO()
        synthetic_slide().save(buf, "JPEG", quality=70)
        ui.root.after(200, lambda: ui.share_frame(buf.getvalue()))
        if args.what == "share-lock":
            ui._apply_lock(True)

    def close():
        ui._keyhook().stop()
        ui.root.destroy()

    ui.root.after(int(args.seconds * 1000), close)
    ui.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
