"""Watchdog: ikki jarayon — agent va kuzatuvchi (guard). Biri o'chirilsa ikkinchisi uni qayta ishga tushiradi.

Tiriklik nomli mutex orqali tekshiriladi (Windows, `Local\\` — foydalanuvchi sessiyasi bo'yicha):
jarayon qanday o'lmasin (Task Manager, taskkill), yadro mutexni bo'shatadi.

To'xtatish (uninstall/yangilash): o'rnatilgan papkada `stop.flag` bo'lsa hech kim qayta ishga tushirmaydi.
Bu papka (C:\\Program Files\\SinfNazorat) ga o'quvchi yoza olmaydi — faqat administrator.
"""
from __future__ import annotations

import logging
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Callable

log = logging.getLogger("agent.watchdog")

ROLE_AGENT, ROLE_GUARD = "agent", "guard"
CHECK_S = 1.0
STARTUP_GRACE_S = 20.0      # yangi jarayon mutex olishini shuncha kutamiz (onefile .exe ochilishi sekin)
CRASH_WINDOW_S, CRASH_MAX, CRASH_BACKOFF_S = 60.0, 5, 30.0
SYNCHRONIZE = 0x00100000
SPAWNED_ENV = "SINF_SPAWNED"

ROOT = Path(__file__).resolve().parent.parent


def frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def mutex_name(role: str) -> str:
    # SINF_INSTANCE — testlarda haqiqiy agent bilan to'qnashmaslik uchun
    suffix = os.environ.get("SINF_INSTANCE", "")
    return "Local\\SinfNazorat" + ("Agent" if role == ROLE_AGENT else "Guard") + suffix


class InstanceLock:
    """Rol uchun yagona nusxa. Jarayon tirik ekan mutex band."""

    def __init__(self):
        self._handle = None

    def acquire(self, role: str) -> bool:
        if sys.platform != "win32":
            return True  # macOS — 9-bosqich
        import ctypes
        k32 = _kernel32()
        if self._handle:
            return True
        h = k32.CreateMutexW(None, False, mutex_name(role))
        if h and ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS — boshqa jarayonniki
            k32.CloseHandle(h)  # handle ochiq qolsa, egasi o'lgandan keyin ham mutex "band" ko'rinadi
            return False
        self._handle = h or None
        return bool(h)

    def release(self) -> None:
        if self._handle and sys.platform == "win32":
            _kernel32().CloseHandle(self._handle)
        self._handle = None


_k32 = None


def _kernel32():
    global _k32
    if _k32 is None:
        import ctypes
        from ctypes import wintypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateMutexW.restype = wintypes.HANDLE
        k32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
        k32.OpenMutexW.restype = wintypes.HANDLE
        k32.OpenMutexW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
        k32.CloseHandle.argtypes = [wintypes.HANDLE]
        _k32 = k32
    return _k32


def is_running(role: str) -> bool:
    if sys.platform != "win32":
        return True
    import ctypes
    k32 = _kernel32()
    h = k32.OpenMutexW(SYNCHRONIZE, False, mutex_name(role))
    if h:
        k32.CloseHandle(h)
        return True
    return ctypes.get_last_error() == 5  # ERROR_ACCESS_DENIED — mavjud, lekin ruxsat yo'q


def install_dir() -> Path:
    return Path(sys.executable).resolve().parent if frozen() else ROOT


def stop_flag_path(config_path: Path) -> Path:
    """Frozen: .exe yonida (Program Files). Dev: config.json yonida."""
    return install_dir() / "stop.flag" if frozen() else config_path.parent / "stop.flag"


def self_command(args: list[str]) -> list[str]:
    if frozen():
        return [sys.executable, *args]
    return [sys.executable, "-m", "agent", *args]


def spawn(args: list[str]) -> subprocess.Popen:
    env = dict(os.environ)
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"  # yangi nusxa o'z vaqtinchalik papkasini ochsin (PyInstaller ≥6.9)
    env[SPAWNED_ENV] = "1"  # o'quvchi emas, watchdog ishga tushirdi — "allaqachon ishlayapti" oynasi chiqmasin
    flags = 0
    if sys.platform == "win32":
        flags = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NO_WINDOW
    cmd = self_command(args)
    log.info("ishga tushirilmoqda: %s", " ".join(cmd[1:]) or cmd[0])
    return subprocess.Popen(cmd, cwd=str(install_dir()), env=env, creationflags=flags, close_fds=True,
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


class Keeper:
    """Sherik rolni tirik ushlab turadi. step() har soniyada chaqiriladi (testlanadigan mantiq)."""

    def __init__(self, peer_role: str, spawn_fn: Callable[[], object], running_fn: Callable[[str], bool],
                 should_run: Callable[[], bool] = lambda: True, clock=time.monotonic):
        self.peer_role, self.spawn_fn, self.running_fn = peer_role, spawn_fn, running_fn
        self.should_run, self.clock = should_run, clock
        self.wait_until = 0.0
        self.proc = None
        self.recent: list[float] = []
        self.spawned = 0

    def step(self) -> bool:
        """True — yangi jarayon ishga tushirildi."""
        now = self.clock()
        if self.running_fn(self.peer_role):
            self.wait_until = 0.0
            self.proc = None
            return False
        if self.proc is not None and getattr(self.proc, "poll", lambda: None)() is not None:
            self.proc = None  # yangi jarayon darhol yiqildi — kutish shart emas (crash-loop chegarasi bor)
            self.wait_until = 0.0
        if now < self.wait_until or not self.should_run():
            return False
        self.recent = [t for t in self.recent if now - t < CRASH_WINDOW_S]
        if len(self.recent) >= CRASH_MAX:
            log.warning("%s tez-tez yiqilmoqda — %d s kutamiz", self.peer_role, CRASH_BACKOFF_S)
            self.recent.clear()
            self.wait_until = now + CRASH_BACKOFF_S
            return False
        try:
            self.proc = self.spawn_fn()
        except OSError:
            log.exception("%s ishga tushmadi", self.peer_role)
            self.proc = None
        self.recent.append(now)
        self.spawned += 1
        self.wait_until = now + STARTUP_GRACE_S
        return True


def guard_agent_side(passthrough: list[str], config_path: Path) -> threading.Thread:
    """Agent jarayonida: kuzatuvchi (guard) tirikligini ta'minlaydigan fon oqimi."""
    flag = stop_flag_path(config_path)
    keeper = Keeper(ROLE_GUARD, lambda: spawn(["--guard", *passthrough]), is_running,
                    should_run=lambda: not flag.exists())

    def loop() -> None:
        while True:
            try:
                keeper.step()
            except Exception:
                log.exception("watchdog xatosi")
            time.sleep(CHECK_S)

    t = threading.Thread(target=loop, name="watchdog", daemon=True)
    t.start()
    return t


def run_guard(passthrough: list[str], config_path: Path, enrolled: Callable[[], bool]) -> int:
    """Kuzatuvchi jarayon: UI yo'q, tarmoq yo'q — faqat agentni qayta ishga tushiradi."""
    lock = InstanceLock()
    if not lock.acquire(ROLE_GUARD):
        log.info("guard allaqachon ishlayapti")
        return 0
    flag = stop_flag_path(config_path)
    keeper = Keeper(ROLE_AGENT, lambda: spawn(passthrough), is_running,
                    should_run=lambda: not flag.exists() and enrolled())
    log.info("guard ishga tushdi (stop flag: %s)", flag)
    while True:
        if flag.exists():
            log.info("stop.flag topildi — guard chiqmoqda")
            return 0
        if not is_running(ROLE_AGENT) and not enrolled() and keeper.wait_until <= time.monotonic():
            # ro'yxatdan o'tmagan agent oynasi yopildi — qayta ochib, o'quvchini bezovta qilmaymiz
            log.info("agent ro'yxatdan o'tmagan va yopilgan — guard chiqmoqda")
            return 0
        try:
            keeper.step()
        except Exception:
            log.exception("guard xatosi")
        time.sleep(CHECK_S)
