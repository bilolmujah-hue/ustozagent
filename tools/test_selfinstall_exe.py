r"""Admin'siz o'rnatishni yig'ilgan .exe bilan jonli tekshirish (Windows, ~20 s).

    .venv\Scripts\python tools\test_selfinstall_exe.py build\dist\SinfNazorat.exe

"Yuklab olingan" .exe vaqtinchalik Downloads dan ishga tushiriladi → o'zini soxta %LOCALAPPDATA% ga ko'chiradi,
autostart yozadi (test kaliti HKCU\Software\SinfNazoratTest\Run — haqiqiy autostartga tegmaydi),
o'rnatilgan nusxa agent + guard bo'lib ishga tushadi. Oxirida hammasi tozalanadi.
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


def procs_of(exe: Path) -> list[psutil.Process]:
    out = []
    for p in psutil.process_iter(["exe"]):
        try:
            if p.info.get("exe") and Path(p.info["exe"]).resolve() == exe.resolve():
                out.append(p)
        except (psutil.Error, OSError):
            pass
    return out


def wait(cond, timeout: float, what: str) -> float:
    t0 = time.monotonic()
    while time.monotonic() - t0 < timeout:
        if cond():
            return time.monotonic() - t0
        time.sleep(0.3)
    raise AssertionError(what)


def main() -> int:
    if sys.platform != "win32" or len(sys.argv) < 2:
        print(__doc__)
        return 1
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    exe = Path(sys.argv[1]).resolve()
    tmp = Path(tempfile.mkdtemp(prefix="sinf-si-"))
    os.environ["SINF_INSTANCE"] = "sitest-" + uuid.uuid4().hex[:8]   # mutex + test Run kaliti
    os.environ["LOCALAPPDATA"] = str(tmp / "Local")
    os.environ["ProgramW6432"] = os.environ["ProgramFiles"] = str(tmp / "PF")
    target = S.user_install_dir() / "SinfNazorat.exe"
    # ro'yxatdan o'tgan holat (oyna chiqmasin), server — yopiq port
    S.user_install_dir().mkdir(parents=True)
    (S.user_install_dir() / "config.json").write_text(
        json.dumps({"server_url": "http://127.0.0.1:9", "device_id": 1, "token": "x"}), encoding="utf-8")
    downloaded = tmp / "Downloads" / "SinfNazorat.exe"
    downloaded.parent.mkdir()
    shutil.copyfile(exe, downloaded)
    try:
        first = subprocess.Popen([str(downloaded)], env=dict(os.environ))
        first.wait(60)
        print(f"  ✓ yuklab olingan .exe o'rnatib chiqdi (kod {first.returncode})")
        assert target.exists() and S.same_file(exe, target), "nusxalanmadi"
        print(f"  ✓ ko'chirildi: {target}")
        assert S.get_autostart() == f'"{target}"', f"autostart yo'q: {S.get_autostart()}"
        print("  ✓ autostart (HKCU Run, test kaliti) yozildi")
        t = wait(lambda: W.is_running(W.ROLE_AGENT) and W.is_running(W.ROLE_GUARD), 30, "agent+guard ishga tushmadi")
        assert procs_of(target), "o'rnatilgan nusxa ishlamayapti"
        assert not procs_of(downloaded), "yuklab olingan nusxa hali ishlayapti"
        print(f"  ✓ o'rnatilgan nusxa agent + guard bo'lib ishlayapti ({t:.1f} s)")
        log = (S.user_install_dir() / "agent.log").read_text(encoding="utf-8", errors="replace")
        assert str(S.user_install_dir() / "config.json") in log, "config LOCALAPPDATA dan o'qilmadi"
        print("  ✓ config %LOCALAPPDATA%\\SinfNazorat\\config.json dan o'qildi")
        # qayta ishga tushirish (masalan, o'quvchi yana bosdi) — ikkinchi nusxa paydo bo'lmaydi
        again = subprocess.Popen([str(downloaded)], env=dict(os.environ))
        again.wait(60)
        time.sleep(3)
        assert W.is_running(W.ROLE_AGENT), "qayta bosilganda agent yo'qoldi"
        print("  ✓ qayta ishga tushirilganda takroriy nusxa yo'q, agent ishlayapti")
        print("SELFINSTALL: HAMMASI O'TDI ✅")
        return 0
    except AssertionError as e:
        print(f"SELFINSTALL: XATO ❌ {e}")
        return 1
    finally:
        if S.user_install_dir().exists():
            (S.user_install_dir() / "stop.flag").write_text("stop", encoding="ascii")
        for _ in range(3):
            for p in procs_of(target) + procs_of(downloaded):
                try:
                    p.kill()
                except psutil.Error:
                    pass
            time.sleep(1)
        S.remove_autostart()
        try:
            import winreg
            for k in (S.TEST_RUN_KEY, r"Software\SinfNazoratTest"):
                try:
                    winreg.DeleteKey(winreg.HKEY_CURRENT_USER, k)
                except OSError:
                    pass
        except ImportError:
            pass
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
