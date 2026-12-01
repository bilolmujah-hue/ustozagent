r"""Watchdog ni jonli tekshirish (Windows, ~30 s):
agent + guard ishga tushadi → agentni o'ldiramiz → guard qayta tiklaydi → guardni o'ldiramiz → agent tiklaydi
→ stop.flag → hech kim tiklamaydi.

    .venv\Scripts\python tools\test_watchdog.py                                   (dev: python -m agent)
    .venv\Scripts\python tools\test_watchdog.py --exe build\dist\SinfNazorat.exe   (yig'ilgan .exe)

Haqiqiy agentga xalaqit bermaydi (alohida SINF_INSTANCE mutex nomlari, vaqtinchalik config, yopiq port).
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import psutil  # noqa: E402

from agent import watchdog as W  # noqa: E402


def procs(cfg: Path, guard: bool) -> list[psutil.Process]:
    out = []
    for p in psutil.process_iter(["cmdline"]):
        cmd = p.info.get("cmdline") or []
        if str(cfg) in cmd and ("--guard" in cmd) == guard:
            out.append(p)
    return out


def kill(cfg: Path, guard: bool) -> None:
    for p in procs(cfg, guard):
        try:
            p.kill()
        except psutil.Error:
            pass


def wait(cond, timeout: float, what: str) -> float:
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout:
        if cond():
            return time.monotonic() - t0
        time.sleep(0.2)
    raise AssertionError(what)


def main() -> int:
    if sys.platform != "win32":
        print("Faqat Windows")
        return 1
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--exe", type=Path, help="yig'ilgan SinfNazorat.exe (watchdog standart yoqilgan)")
    args = ap.parse_args()
    os.environ["SINF_INSTANCE"] = "wdtest-" + uuid.uuid4().hex[:8]
    tmp = Path(tempfile.mkdtemp(prefix="sinf-wd-"))
    cfg = tmp / "config.json"
    cfg.write_text(json.dumps({"server_url": "http://127.0.0.1:9", "device_id": 1, "token": "x"}), encoding="utf-8")
    # frozen: stop.flag .exe yonida; dev: config.json yonida
    stop_flag = args.exe.resolve().parent / "stop.flag" if args.exe else tmp / "stop.flag"
    stop_flag.unlink(missing_ok=True)
    cmd = ([str(args.exe.resolve()), "--portable", "--config", str(cfg)] if args.exe
           else [sys.executable, "-m", "agent", "--watchdog", "--config", str(cfg)])
    flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
    subprocess.Popen(cmd, cwd=ROOT, creationflags=flags, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        t = wait(lambda: W.is_running(W.ROLE_AGENT) and W.is_running(W.ROLE_GUARD), 30, "agent+guard ishga tushmadi")
        print(f"  ✓ agent va guard ishga tushdi ({t:.1f} s)")

        kill(cfg, guard=False)
        wait(lambda: not W.is_running(W.ROLE_AGENT), 5, "agent o'lmadi")
        t = wait(lambda: W.is_running(W.ROLE_AGENT), 25, "guard agentni tiklamadi")
        print(f"  ✓ agent o'ldirildi → guard {t:.1f} s da qayta ishga tushirdi")

        kill(cfg, guard=True)
        wait(lambda: not W.is_running(W.ROLE_GUARD), 5, "guard o'lmadi")
        t = wait(lambda: W.is_running(W.ROLE_GUARD), 25, "agent guardni tiklamadi")
        print(f"  ✓ guard o'ldirildi → agent {t:.1f} s da qayta ishga tushirdi")

        stop_flag.write_text("stop", encoding="utf-8")
        kill(cfg, guard=False)
        wait(lambda: not W.is_running(W.ROLE_GUARD), 8, "stop.flag bo'lsa ham guard chiqmadi")
        time.sleep(3)
        assert not W.is_running(W.ROLE_AGENT), "stop.flag bo'lsa ham agent tiklandi"
        print("  ✓ stop.flag: agent tiklanmadi, guard o'zi chiqdi")
        print("WATCHDOG: HAMMASI O'TDI ✅")
        return 0
    except AssertionError as e:
        print(f"WATCHDOG: XATO ❌ {e}")
        return 1
    finally:
        stop_flag.write_text("stop", encoding="utf-8")
        kill(cfg, guard=True)
        kill(cfg, guard=False)
        time.sleep(1)
        stop_flag.unlink(missing_ok=True)


if __name__ == "__main__":
    sys.exit(main())
