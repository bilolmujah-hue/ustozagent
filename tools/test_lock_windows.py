"""Bloklash oynasini qo'lda sinash (Windows). 15 soniyadan keyin o'zi yopiladi.

    python tools/test_lock_windows.py            # qo'lda: 15 s bloklanadi
    python tools/test_lock_windows.py --auto     # avtomatik: 4 s, natijani o'zi tekshiradi

Qo'lda sinovda quyidagilarni bosib ko'ring — hammasi BLOKLANGAN bo'lishi kerak:
    Win, Win+D, Win+Tab, Alt+Tab, Alt+F4, Alt+Esc, Ctrl+Esc, Ctrl+Shift+Esc
Ctrl+Alt+Del ishlaydi — bu Windows cheklovi (docs/LIMITATIONS.md).

--auto rejimida ekran faqat xotirada tekshiriladi (markaziy piksel rangi), diskka hech narsa yozilmaydi.
"""
from __future__ import annotations

import argparse
import ctypes
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agent.capture import ScreenGrabber  # noqa: E402
from agent.main import set_dpi_aware  # noqa: E402
from agent.ui_tk import LOCK_BG, TkUI  # noqa: E402


def press_win_key() -> None:
    """Win tugmasini dasturiy bosish (hook uni ushlashi kerak)."""
    user32 = ctypes.windll.user32
    user32.keybd_event(0x5B, 0, 0, 0)
    user32.keybd_event(0x5B, 0, 2, 0)


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # Windows konsolida ✓ belgisi
    p = argparse.ArgumentParser()
    p.add_argument("--seconds", type=float, default=15)
    p.add_argument("--auto", action="store_true")
    args = p.parse_args()
    if sys.platform != "win32":
        print("Bu test faqat Windows uchun")
        return 1
    seconds = 4 if args.auto else args.seconds
    set_dpi_aware()
    grabber = ScreenGrabber()
    ui = TkUI(monitors=grabber.monitors)
    ui.name = "Test o'quvchi"
    result: dict = {}

    def scenario():
        time.sleep(0.5)
        ui.set_connected(True)
        ui.set_lesson(True)
        ui.apply_lock(True)
        print(f"Bloklandi. {seconds:.0f} soniyadan keyin ochiladi...", flush=True)
        if args.auto:
            time.sleep(1.5)
            press_win_key()
            time.sleep(0.5)
            img = ScreenGrabber().grab()  # alohida oqim — o'z mss obyekti; faqat xotirada
            px = img.getpixel((int(img.width * 0.05), int(img.height * 0.05)))  # burchak — toza fon
            result["pixel"] = px
            result["blocked"] = ui._keyhook().blocked
            result["windows"] = len(ui.lock_windows)
            time.sleep(max(0, seconds - 2.5))
        else:
            time.sleep(seconds)
        ui.apply_lock(False)
        time.sleep(0.5)
        result["unlocked"] = not ui.lock_windows and not ui._keyhook().active
        ui.set_lesson(False)
        time.sleep(0.3)
        ui.quit()

    threading.Thread(target=scenario, daemon=True).start()
    ui.run()
    print("Ochildi.")
    if not args.auto:
        return 0
    expected = tuple(int(LOCK_BG[i:i + 2], 16) for i in (1, 3, 5))
    px = result.get("pixel", (0, 0, 0))
    checks = {
        "bloklash oynalari ochildi (har monitor)": result.get("windows", 0) == len(grabber.monitors()),
        f"ekran qoplangan (piksel {px} ≈ {expected})": all(abs(a - b) <= 8 for a, b in zip(px, expected)),
        "Win tugmasi hook tomonidan bloklandi": result.get("blocked", 0) >= 1,
        "ochilgandan keyin oyna va hook olib tashlandi": result.get("unlocked", False),
    }
    for name, ok in checks.items():
        print(("  ✓ " if ok else "  ✗ ") + name)
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
