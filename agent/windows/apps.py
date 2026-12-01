"""Windows: faol oyna sarlavhasi + jarayon nomi (win32gui + psutil), fondagi jarayonlar va ko'rinib turgan oynalar.

Import vaqtida pywin32 talab qilinmaydi (boshqa OS da yiqilmasin) — modullar birinchi chaqiruvda yuklanadi.
"""
from __future__ import annotations

import ctypes
import logging
import os

log = logging.getLogger("agent.apps")

DWMWA_CLOAKED = 14


class WindowsApps:
    def __init__(self, ignore_pids: set[int] | None = None):
        import psutil
        import win32gui
        import win32process
        self._psutil, self._gui, self._proc = psutil, win32gui, win32process
        self.ignore_pids = {os.getpid()} | set(ignore_pids or ())
        try:
            self._dwm = ctypes.windll.dwmapi
        except (AttributeError, OSError):
            self._dwm = None

    def _pid(self, hwnd: int) -> int:
        try:
            return self._proc.GetWindowThreadProcessId(hwnd)[1]
        except Exception:
            return 0

    def _name(self, pid: int) -> str:
        try:
            return self._psutil.Process(pid).name()
        except Exception:
            return ""

    def _cloaked(self, hwnd: int) -> bool:
        """UWP ning yashirin (cloaked) oynalari ko'rinmaydi, lekin IsWindowVisible=True qaytaradi."""
        if self._dwm is None:
            return False
        val = ctypes.c_int(0)
        try:
            self._dwm.DwmGetWindowAttribute(hwnd, DWMWA_CLOAKED, ctypes.byref(val), ctypes.sizeof(val))
        except Exception:
            return False
        return val.value != 0

    def _uwp_child(self, hwnd: int, host_pid: int) -> int | None:
        """UWP ilovalarda faol oyna ApplicationFrameHost ga tegishli — haqiqiy jarayon bola oynada."""
        found: list[int] = []

        def cb(child, _):
            pid = self._pid(child)
            if pid and pid != host_pid:
                found.append(pid)
                return False
            return True

        try:
            self._gui.EnumChildWindows(hwnd, cb, None)
        except Exception:
            pass  # cb False qaytarganda pywin32 xato tashlashi mumkin
        return found[0] if found else None

    def foreground(self) -> tuple[str, str] | None:
        """(sarlavha, jarayon nomi) yoki None (oyna yo'q / agentning o'z oynasi)."""
        hwnd = self._gui.GetForegroundWindow()
        if not hwnd:
            return None
        pid = self._pid(hwnd)
        if not pid or pid in self.ignore_pids:
            return None
        title = self._gui.GetWindowText(hwnd) or ""
        name = self._name(pid)
        if name.lower() == "applicationframehost.exe":
            child = self._uwp_child(hwnd, pid)
            if child:
                name = self._name(child) or name
        return title, name

    def background(self) -> tuple[list[str], list[str]]:
        """(jarayon nomlari, ko'rinib turgan oynalar sarlavhalari)."""
        names: set[str] = set()
        for p in self._psutil.process_iter(["pid", "name"]):
            info = p.info
            if info.get("pid") in self.ignore_pids:
                continue
            if info.get("name"):
                names.add(info["name"])
        titles: list[str] = []

        def cb(hwnd, _):
            try:
                if not self._gui.IsWindowVisible(hwnd) or self._cloaked(hwnd):
                    return True
                title = self._gui.GetWindowText(hwnd)
                if title and self._pid(hwnd) not in self.ignore_pids:
                    titles.append(title)
            except Exception:
                pass
            return True

        try:
            self._gui.EnumWindows(cb, None)
        except Exception:
            log.debug("EnumWindows xatosi", exc_info=True)
        return sorted(names), titles
