"""Admin'siz o'rnatish (o'quvchi o'zi yuklab olib ishga tushiradi).

Yuklab olingan `SinfNazorat.exe` (masalan, Downloads dan) birinchi ishga tushganda:
  1. o'zini `%LOCALAPPDATA%\\SinfNazorat\\SinfNazorat.exe` ga ko'chiradi (eski versiya bo'lsa — to'xtatib almashtiradi);
  2. joriy foydalanuvchi uchun autostart: `HKCU\\...\\CurrentVersion\\Run` → "SinfNazorat";
  3. o'rnatilgan nusxani ishga tushirib, o'zi chiqadi.
Agar admin o'rnatish (`C:\\Program Files\\SinfNazorat`) bo'lsa — o'sha ishga tushiriladi, hech narsa ko'chirilmaydi.

Rejimlar (`classify`): "admin" (Program Files), "user" (%LOCALAPPDATA%), "portable" (boshqa joy → o'rnatiladi).
Import vaqtida Windows modullari talab qilinmaydi.
"""
from __future__ import annotations

import hashlib
import logging
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

log = logging.getLogger("agent.install")

APP = "SinfNazorat"
EXE_NAME = "SinfNazorat.exe"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
TEST_RUN_KEY = r"Software\SinfNazoratTest\Run"  # SINF_INSTANCE (testlar) — haqiqiy autostartga tegmaydi


def run_key() -> str:
    return TEST_RUN_KEY if os.environ.get("SINF_INSTANCE") else RUN_KEY


def user_install_dir() -> Path:
    return Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / APP


def admin_install_dir() -> Path:
    base = os.environ.get("ProgramW6432") or os.environ.get("ProgramFiles") or r"C:\Program Files"
    return Path(base) / APP


def _under(path: Path, folder: Path) -> bool:
    try:
        path.resolve().relative_to(folder.resolve())
        return True
    except (ValueError, OSError):
        return False


def classify(exe: Path, user_dir: Path | None = None, admin_dir: Path | None = None) -> str:
    if _under(exe, admin_dir or admin_install_dir()):
        return "admin"
    if _under(exe, user_dir or user_install_dir()):
        return "user"
    return "portable"


def _digest(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def same_file(a: Path, b: Path) -> bool:
    try:
        return a.stat().st_size == b.stat().st_size and _digest(a) == _digest(b)
    except OSError:
        return False


def remove_mark_of_web(p: Path) -> None:
    """Internetdan yuklangan belgisi (Zone.Identifier) — o'rnatilgan nusxada SmartScreen qayta so'ramasin."""
    try:
        os.remove(str(p) + ":Zone.Identifier")
    except OSError:
        pass


# ---------------------------------------------------------------- autostart (HKCU Run)

def set_autostart(exe: Path, key_path: str | None = None, name: str = APP) -> bool:
    try:
        import winreg
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, key_path or run_key()) as k:
            winreg.SetValueEx(k, name, 0, winreg.REG_SZ, f'"{exe}"')
        return True
    except OSError:
        log.exception("autostart yozilmadi")
        return False


def get_autostart(key_path: str | None = None, name: str = APP) -> str | None:
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path or run_key()) as k:
            return winreg.QueryValueEx(k, name)[0]
    except OSError:
        return None


def remove_autostart(key_path: str | None = None, name: str = APP) -> None:
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path or run_key(), 0, winreg.KEY_SET_VALUE) as k:
            winreg.DeleteValue(k, name)
    except OSError:
        pass


# ---------------------------------------------------------------- jarayonlar

def stop_installed(target: Path, timeout: float = 8.0) -> None:
    """O'rnatilgan nusxaning (agent + guard) jarayonlarini to'xtatadi. Avval stop.flag — guard qayta tiklamasin."""
    import psutil
    me = os.getpid()
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        found = False
        for p in psutil.process_iter(["pid", "exe"]):
            try:
                if p.info["pid"] != me and p.info.get("exe") and Path(p.info["exe"]).resolve() == target.resolve():
                    found = True
                    p.kill()
            except (psutil.Error, OSError):
                pass
        if not found:
            return
        time.sleep(0.5)


def same_path(a: Path, b: Path) -> bool:
    return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def other_instances() -> list[tuple[int, Path]]:
    """Shu sessiyadagi boshqa SinfNazorat.exe jarayonlari (o'zim va onefile bootloader-otam bundan mustasno)."""
    import psutil
    skip = {os.getpid(), os.getppid()}
    out: list[tuple[int, Path]] = []
    for p in psutil.process_iter(["pid", "name", "exe"]):
        try:
            exe = p.info.get("exe")
            if p.info["pid"] in skip or not exe or Path(exe).name.lower() != EXE_NAME.lower():
                continue
            out.append((p.info["pid"], Path(exe)))
        except (psutil.Error, OSError):
            pass
    return out


def conflict_action(me: Path, others: list[Path], admin_dir: Path | None = None) -> str:
    """Agent mutexi band bo'lganda nima qilish kerak.

    "notify"   — aynan shu .exe allaqachon ishlayapti (ikki marta bosildi) → xabar ko'rsatamiz;
    "exit"     — administrator o'rnatgan nusxa ishlayapti → u ustun, jim chiqamiz;
    "takeover" — boshqa joydagi (eski/sinov/Downloads) nusxa → to'xtatib, o'rnini egallaymiz.
    """
    if any(same_path(o, me) for o in others):
        return "notify"
    if any(_under(o, admin_dir or admin_install_dir()) for o in others):
        return "exit"
    return "takeover" if others else "notify"


def kill_pids(pids: list[int], timeout: float = 8.0) -> None:
    import psutil
    procs = []
    for pid in pids:
        try:
            p = psutil.Process(pid)
            p.kill()
            procs.append(p)
        except psutil.Error:
            pass
    psutil.wait_procs(procs, timeout=timeout)


def launch(exe: Path, args: list[str] | None = None) -> None:
    env = dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1")
    flags = subprocess.CREATE_NEW_PROCESS_GROUP | getattr(subprocess, "DETACHED_PROCESS", 0) \
        if sys.platform == "win32" else 0
    subprocess.Popen([str(exe), *(args or [])], cwd=str(exe.parent), env=env, creationflags=flags, close_fds=True,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def install_copy(src: Path, target_dir: Path) -> Path:
    """src → target_dir/SinfNazorat.exe. Ishlab turgan eski nusxa bo'lsa — to'xtatib almashtiradi."""
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / EXE_NAME
    flag = target_dir / "stop.flag"
    if target.exists() and same_file(src, target):
        # o'quvchi faylni o'zi ishga tushirdi — chala o'chirishdan qolgan stop.flag agentni jim to'xtatmasin
        flag.unlink(missing_ok=True)
        return target
    flag.write_text("update", encoding="ascii")
    try:
        if target.exists():
            stop_installed(target)
        tmp = target_dir / (EXE_NAME + ".new")
        shutil.copyfile(src, tmp)
        for _ in range(20):  # eski fayl hali band bo'lishi mumkin
            try:
                os.replace(tmp, target)
                break
            except PermissionError:
                time.sleep(0.5)
        else:
            raise PermissionError(f"{target} band — almashtirib bo'lmadi")
        remove_mark_of_web(target)
    finally:
        flag.unlink(missing_ok=True)
    log.info("o'rnatildi: %s", target)
    return target


def handoff(exe: Path, passthrough: list[str]) -> bool:
    """Portativ ishga tushirilgan bo'lsa — o'rnatib, o'rnatilgan nusxani ishga tushiradi. True — bu jarayon chiqsin."""
    mode = classify(exe)
    if mode == "user":
        if get_autostart() != f'"{exe}"':
            set_autostart(exe)  # o'chirib yuborilgan bo'lsa tiklanadi
        return False
    if mode == "admin":
        return False
    admin_exe = admin_install_dir() / EXE_NAME
    if admin_exe.exists():
        log.info("admin o'rnatish bor — %s ishga tushirilmoqda", admin_exe)
        launch(admin_exe, passthrough)
        return True
    target = install_copy(exe, user_install_dir())
    set_autostart(target)
    launch(target, passthrough)
    return True


def uninstall_user(exe: Path) -> str:
    """Foydalanuvchi rejimidagi o'rnatishni o'chiradi (admin rejimi — uninstall.bat)."""
    if classify(exe) == "admin":
        return "Bu kompyuterda administrator o'rnatgan. O'chirish: uninstall.bat (administrator)."
    d = user_install_dir()
    d.mkdir(parents=True, exist_ok=True)
    (d / "stop.flag").write_text("uninstall", encoding="ascii")
    remove_autostart()
    target = d / EXE_NAME
    if target.exists():
        stop_installed(target)
    for name in ("config.json",):
        (d / name).unlink(missing_ok=True)
    # ishlab turgan .exe ni o'zi o'chira olmaydi — 3 soniyadan keyin cmd o'chiradi
    if sys.platform == "win32":
        subprocess.Popen(f'cmd /c ping 127.0.0.1 -n 4 >nul & rmdir /s /q "{d}"', shell=True,
                         creationflags=subprocess.CREATE_NO_WINDOW, close_fds=True)
    return "Sinf nazorat o'chirildi. Qurilmani ustoz panelidan ham o'chiring."


def message_box(text: str, title: str = "Sinf nazorat") -> None:
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.user32.MessageBoxW(None, text, title, 0x40)
            return
        except Exception:
            pass
    print(text)
