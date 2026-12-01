r"""Ilova nazoratini qo'lda tekshirish (Windows): faol oyna va fondagi taqiqlangan narsalarni ko'rsatadi.

    .venv\Scripts\python tools\test_apps_windows.py [--seconds 30] [--whitelist code,chrome]

Brauzerda YouTube oching, Notepad ni oching va h.k. — har 2 s da natija chiqadi. Serverga hech narsa yuborilmaydi.
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agent.policy import AlertDeduper, check_background, check_foreground  # noqa: E402
from server.db import DEFAULT_BLOCKLIST  # noqa: E402


def main() -> int:
    if sys.platform != "win32":
        print("Faqat Windows")
        return 1
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser()
    p.add_argument("--seconds", type=int, default=30)
    p.add_argument("--whitelist", default="", help="vergul bilan; berilsa whitelist rejimi")
    args = p.parse_args()
    wl = [x.strip().lower() for x in args.whitelist.split(",") if x.strip()]
    policy = {"mode": "whitelist" if wl else "blocklist", "blocklist": DEFAULT_BLOCKLIST, "whitelist": wl}
    print(f"Rejim: {policy['mode']}  ({args.seconds} s)")

    from agent.windows.apps import WindowsApps
    apps, dedupe = WindowsApps(), AlertDeduper()
    end, next_bg = time.monotonic() + args.seconds, 0.0
    while time.monotonic() < end:
        fg = apps.foreground()
        alerts = [a for a in [check_foreground(policy, *fg) if fg else None] if a]
        if time.monotonic() >= next_bg:
            next_bg = time.monotonic() + 10
            procs, titles = apps.background()
            alerts += check_background(policy, procs, titles)
            print(f"  fon: {len(procs)} jarayon, {len(titles)} oyna")
        print(f"faol: {fg[1] if fg else '-'} | {fg[0][:70] if fg else ''}")
        for a in alerts:
            print(f"  ⚠️ ALERT {a.kind}: {a.match} ({a.process or a.title[:50]})"
                  + ("" if dedupe.accept(a) else "  [dedupe — yuborilmasdi]"))
        time.sleep(2)
    return 0


if __name__ == "__main__":
    sys.exit(main())
