"""Admin'siz o'rnatish: rejimni aniqlash, nusxalash, Zone.Identifier, HKCU autostart (test kaliti)."""
import sys
from pathlib import Path

import pytest

from agent import selfinstall as S

win = pytest.mark.skipif(sys.platform != "win32", reason="faqat Windows")
TEST_KEY = r"Software\SinfNazoratTest\Run"   # haqiqiy Run kalitiga tegmaymiz


def test_classify(tmp_path):
    user, admin = tmp_path / "Local" / "SinfNazorat", tmp_path / "Program Files" / "SinfNazorat"
    kw = dict(user_dir=user, admin_dir=admin)
    assert S.classify(user / "SinfNazorat.exe", **kw) == "user"
    assert S.classify(admin / "SinfNazorat.exe", **kw) == "admin"
    assert S.classify(tmp_path / "Downloads" / "SinfNazorat.exe", **kw) == "portable"
    assert S.classify(tmp_path / "Local" / "SinfNazoratX" / "a.exe", **kw) == "portable"


def test_install_copy_and_update(tmp_path):
    src = tmp_path / "Downloads" / "SinfNazorat.exe"
    src.parent.mkdir()
    src.write_bytes(b"MZ-v1")
    target_dir = tmp_path / "Local" / "SinfNazorat"
    t = S.install_copy(src, target_dir)
    assert t.read_bytes() == b"MZ-v1" and not (target_dir / "stop.flag").exists()
    mtime = t.stat().st_mtime_ns
    S.install_copy(src, target_dir)  # bir xil fayl — qayta yozilmaydi
    assert t.stat().st_mtime_ns == mtime
    src.write_bytes(b"MZ-v2-yangi")
    S.install_copy(src, target_dir)
    assert t.read_bytes() == b"MZ-v2-yangi"
    assert not list(target_dir.glob("*.new"))


@win
def test_mark_of_web_removed(tmp_path):
    src = tmp_path / "dl" / "SinfNazorat.exe"
    src.parent.mkdir()
    src.write_bytes(b"MZ")
    try:
        with open(str(src) + ":Zone.Identifier", "w") as f:
            f.write("[ZoneTransfer]\nZoneId=3\n")
    except OSError:
        pytest.skip("NTFS ADS yo'q")
    t = S.install_copy(src, tmp_path / "inst")
    with pytest.raises(OSError):
        open(str(t) + ":Zone.Identifier").close()


@win
def test_autostart_registry_test_key():
    import winreg
    exe = Path(r"C:\Users\x\AppData\Local\SinfNazorat\SinfNazorat.exe")
    try:
        assert S.get_autostart(TEST_KEY) is None
        assert S.set_autostart(exe, TEST_KEY)
        assert S.get_autostart(TEST_KEY) == f'"{exe}"'
        S.remove_autostart(TEST_KEY)
        assert S.get_autostart(TEST_KEY) is None
    finally:
        S.remove_autostart(TEST_KEY)
        for k in (r"Software\SinfNazoratTest\Run", r"Software\SinfNazoratTest"):
            try:
                winreg.DeleteKey(winreg.HKEY_CURRENT_USER, k)
            except OSError:
                pass


def test_handoff_noop_when_installed(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(S, "user_install_dir", lambda: tmp_path / "Local" / "SinfNazorat")
    monkeypatch.setattr(S, "admin_install_dir", lambda: tmp_path / "PF" / "SinfNazorat")
    monkeypatch.setattr(S, "get_autostart", lambda *a: None)
    monkeypatch.setattr(S, "set_autostart", lambda exe, *a: calls.append(("auto", exe)) or True)
    monkeypatch.setattr(S, "launch", lambda exe, args=None: calls.append(("launch", exe)))
    # o'rnatilgan nusxa: chiqmaydi, faqat autostart tiklanadi
    installed = tmp_path / "Local" / "SinfNazorat" / "SinfNazorat.exe"
    assert S.handoff(installed, []) is False and calls == [("auto", installed)]
    # yuklab olingan: o'rnatadi, ishga tushiradi, chiqadi
    calls.clear()
    dl = tmp_path / "Downloads" / "SinfNazorat.exe"
    dl.parent.mkdir()
    dl.write_bytes(b"MZ")
    assert S.handoff(dl, ["--debug"]) is True
    assert installed.read_bytes() == b"MZ"
    assert calls == [("auto", installed), ("launch", installed)]
    # admin o'rnatish bor: o'shani ishga tushiradi, ko'chirmaydi
    calls.clear()
    admin_exe = tmp_path / "PF" / "SinfNazorat" / "SinfNazorat.exe"
    admin_exe.parent.mkdir(parents=True)
    admin_exe.write_bytes(b"MZ-admin")
    assert S.handoff(dl, []) is True and calls == [("launch", admin_exe)]


def test_conflict_action(tmp_path):
    admin = tmp_path / "PF" / "SinfNazorat"
    me = tmp_path / "Local" / "SinfNazorat" / "SinfNazorat.exe"
    old = tmp_path / "Desktop" / "build" / "dist" / "SinfNazorat.exe"
    dl = tmp_path / "Downloads" / "SinfNazorat (1).exe"
    act = lambda others: S.conflict_action(me, others, admin_dir=admin)  # noqa: E731
    assert act([old]) == "takeover"                         # eski sinov nusxasi → o'rnini egallaymiz
    assert act([old, dl]) == "takeover"
    assert act([me]) == "notify"                            # ikki marta bosildi
    assert act([me, old]) == "notify"                       # o'zimiz ishlayapmiz — begonaga tegmaymiz
    assert act([admin / "SinfNazorat.exe"]) == "exit"       # admin o'rnatgan nusxa ustun
    assert act([]) == "notify"                              # mutex .exe bo'lmagan jarayonda (dev)


def test_same_file_clears_leftover_stop_flag(tmp_path):
    src = tmp_path / "Downloads" / "SinfNazorat.exe"
    src.parent.mkdir()
    src.write_bytes(b"MZ-v1")
    target_dir = tmp_path / "Local" / "SinfNazorat"
    S.install_copy(src, target_dir)
    (target_dir / "stop.flag").write_text("uninstall")      # chala o'chirishdan qolgan
    S.install_copy(src, target_dir)
    assert not (target_dir / "stop.flag").exists()
