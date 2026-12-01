"""Low-level keyboard hook (faqat bloklangan paytda): Win, Alt+Tab, Alt+F4, Alt+Esc, Ctrl+Esc,
Ctrl+Shift+Esc, Alt+Space ni bloklaydi.

pywin32 da SetWindowsHookEx(WH_KEYBOARD_LL) yo'q, shuning uchun ctypes ishlatiladi.
Ctrl+Alt+Del ni oddiy dastur bloklay olmaydi (Windows xavfsizlik ketma-ketligi) — LIMITATIONS.md ga qarang.
"""
from __future__ import annotations

import logging
import sys
import threading

log = logging.getLogger("agent.keyhook")

VK_TAB, VK_ESCAPE, VK_SPACE, VK_F4 = 0x09, 0x1B, 0x20, 0x73
VK_LWIN, VK_RWIN, VK_APPS = 0x5B, 0x5C, 0x5D
VK_CONTROL = 0x11
LLKHF_ALTDOWN = 0x20


def should_block(vk: int, alt: bool, ctrl: bool) -> bool:
    """Qaysi tugmalar bloklanadi (platformaga bog'liq emas — testlanadi)."""
    if vk in (VK_LWIN, VK_RWIN, VK_APPS):
        return True
    if alt and vk in (VK_TAB, VK_ESCAPE, VK_F4, VK_SPACE):
        return True
    if ctrl and vk == VK_ESCAPE:  # Ctrl+Esc va Ctrl+Shift+Esc (Task Manager)
        return True
    return False


class KeyboardBlocker:
    """start() — hook o'rnatadi (alohida oqim + xabar sikli), stop() — olib tashlaydi."""

    def __init__(self):
        self.blocked = 0
        self._thread: threading.Thread | None = None
        self._thread_id: int | None = None
        self._ready = threading.Event()
        self.installed = False

    @property
    def active(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> bool:
        if sys.platform != "win32" or self.active:
            return self.active
        self._ready.clear()
        self._thread = threading.Thread(target=self._run, name="keyhook", daemon=True)
        self._thread.start()
        self._ready.wait(3)
        return self.installed

    def stop(self) -> None:
        if not self.active or self._thread_id is None:
            return
        import ctypes
        ctypes.windll.user32.PostThreadMessageW(self._thread_id, 0x0012, 0, 0)  # WM_QUIT
        self._thread.join(3)
        self._thread = None

    def _run(self) -> None:
        import ctypes
        from ctypes import wintypes

        user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
        LRESULT = ctypes.c_ssize_t

        class KBDLLHOOKSTRUCT(ctypes.Structure):
            _fields_ = [("vkCode", wintypes.DWORD), ("scanCode", wintypes.DWORD), ("flags", wintypes.DWORD),
                        ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]

        HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)
        user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD]
        user32.SetWindowsHookExW.restype = wintypes.HHOOK
        user32.CallNextHookEx.argtypes = [wintypes.HHOOK, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
        user32.CallNextHookEx.restype = LRESULT
        user32.UnhookWindowsHookEx.argtypes = [wintypes.HHOOK]
        user32.GetAsyncKeyState.restype = ctypes.c_short
        kernel32.GetModuleHandleW.restype = wintypes.HMODULE

        def proc(n_code, w_param, l_param):
            try:
                if n_code == 0:
                    kb = ctypes.cast(l_param, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
                    alt = bool(kb.flags & LLKHF_ALTDOWN)
                    ctrl = bool(user32.GetAsyncKeyState(VK_CONTROL) & 0x8000)
                    if should_block(kb.vkCode, alt, ctrl):
                        self.blocked += 1
                        return 1
            except Exception:
                pass
            return user32.CallNextHookEx(None, n_code, w_param, l_param)

        callback = HOOKPROC(proc)  # GC yig'ib olmasligi uchun lokal havola sikl tugaguncha turadi
        self._thread_id = kernel32.GetCurrentThreadId()
        hook = user32.SetWindowsHookExW(13, callback, kernel32.GetModuleHandleW(None), 0)  # WH_KEYBOARD_LL
        self.installed = bool(hook)
        self._ready.set()
        if not hook:
            log.error("keyboard hook o'rnatilmadi: %s", ctypes.GetLastError())
            return
        log.info("keyboard hook o'rnatildi")
        msg = wintypes.MSG()
        try:
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        finally:
            user32.UnhookWindowsHookEx(hook)
            self.installed = False
            log.info("keyboard hook olib tashlandi")
