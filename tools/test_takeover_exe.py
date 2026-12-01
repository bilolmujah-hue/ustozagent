r"""Eski nusxa ishlab turganda yangi .exe ism oynasini ochishini jonli tekshirish (Windows, ~30 s).

    .venv\Scripts\python tools\test_takeover_exe.py build\dist\SinfNazorat.exe

Holat (real hodisa): boshqa joydagi eski/sinov agent (agent + guard) mutexni ushlab turibdi va
%LOCALAPPDATA%\SinfNazorat\config.json da boshqa serverning eski tokeni qolgan. O'quvchi yangi .exe ni
"Downloads" dan ishga tushiradi → o'rnatilgan nusxa eskisini to'xtatib, eski config'ni e'tiborsiz qoldirib,
ism oynasini ochishi kerak. Soxta LOCALAPPDATA, test mutex (SINF_INSTANCE) va test Run kaliti; oxirida tozalanadi.
.exe ichidagi SERVER_URL "http://eski-server.example" bo'lmasligi kerak (masalan build_exe.bat http://127.0.0.1:9).
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import psutil  # noqa: E402

from agent import selfinstall as S  # noqa: E402
from agent import watchdog as W  # noqa: E402
from test_selfinstall_exe import procs_of, wait  # noqa: E402

STALE_SERVER = "http://eski-server.example"


def main() -> int:
    if sys.platform != "win32" or len(sys.argv) < 2:
        print(__doc__)
        return 1
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    exe = Path(sys.argv[1]).resolve()
    tmp = Path(tempfile.mkdtemp(prefix="sinf-to-"))
    os.environ["SINF_INSTANCE"] = "totest-" + uuid.uuid4().hex[:8]
    os.environ["LOCALAPPDATA"] = str(tmp / "Local")
    os.environ["ProgramW6432"] = os.environ["ProgramFiles"] = str(tmp / "PF")
    old_dir, dl_dir, inst_dir = tmp / "OldBuild", tmp / "Downloads", tmp / "Local" / "SinfNazorat"
    for d in (old_dir, dl_dir, inst_dir):
        d.mkdir(parents=True)
    old_exe, dl_exe, installed = old_dir / S.EXE_NAME, dl_dir / "SinfNazorat (1).exe", inst_dir / S.EXE_NAME
    shutil.copyfile(exe, old_exe)
    shutil.copyfile(exe, dl_exe)
    old_cfg = old_dir / "config.json"
    old_cfg.write_text(json.dumps({"server_url": "http://127.0.0.1:9", "device_id": 1, "token": "x"}), "utf-8")
    (inst_dir / "config.json").write_text(
        json.dumps({"server_url": STALE_SERVER, "device_id": 7, "token": "eski", "name": "Sinov"}), "utf-8")
    log = inst_dir / "agent.log"
    ok = False
    try:
        # 1) eski sinov nusxasi: agent + guard, ro'yxatdan o'tgan (oyna yo'q)
        subprocess.Popen([str(old_exe), "--portable", "--config", str(old_cfg)], cwd=old_dir)
        wait(lambda: W.is_running(W.ROLE_AGENT) and W.is_running(W.ROLE_GUARD), 40, "eski agent+guard ishga tushmadi")
        print(f"  ✓ eski nusxa ishlayapti ({len(procs_of(old_exe))} jarayon)")

        # 2) o'quvchi yangi faylni "Downloads" dan ishga tushiradi
        subprocess.Popen([str(dl_exe)], cwd=dl_dir)
        wait(lambda: installed.exists(), 40, "o'rnatilmadi")
        text = lambda: log.read_text("utf-8", errors="replace") if log.exists() else ""  # noqa: E731
        t = wait(lambda: "to'xtatilmoqda" in text(), 40, "eski nusxa to'xtatilmadi:\n" + text())
        print(f"  ✓ eski nusxa aniqlandi va to'xtatildi ({t:.1f} s)")
        wait(lambda: not procs_of(old_exe), 15, "eski jarayonlar hali tirik")
        wait(lambda: "boshqa serverga tegishli" in text(), 20, "eski config e'tiborsiz qolmadi:\n" + text())
        print("  ✓ boshqa serverning eski config'i hisobga olinmadi")
        wait(lambda: "ishga tushdi" in text() and W.is_running(W.ROLE_AGENT), 20, "yangi agent ishga tushmadi")
        p = next((p for p in procs_of(installed)), None)
        assert p is not None, "o'rnatilgan nusxa jarayoni yo'q"
        time.sleep(3)
        assert "allaqachon ishlayapti" not in text(), text()
        assert not procs_of(old_exe), "eski nusxa qayta tirildi"
        print(f"  ✓ o'rnatilgan agent mutexni oldi va ism oynasini ochdi ({len(procs_of(installed))} jarayon)")
        ok = True
    finally:
        for d in (old_dir, inst_dir):
            (d / "stop.flag").write_text("test", encoding="ascii")
        for target in (installed, old_exe, dl_exe):
            for p in procs_of(target):
                try:
                    p.kill()
                except psutil.Error:
                    pass
        time.sleep(1.5)
        S.remove_autostart()
        try:
            import winreg
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, r"Software\SinfNazoratTest\Run")
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, r"Software\SinfNazoratTest")
        except OSError:
            pass
        if not ok and log.exists():
            print("--- agent.log:\n" + log.read_text("utf-8", errors="replace"))
        shutil.rmtree(tmp, ignore_errors=True)
    print("TAKEOVER: HAMMASI O'TDI ✅" if ok else "TAKEOVER: XATO ❌")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
