"""Tkinter UI (asosiy oqimda): ro'yxatdan o'tish oynasi, "Dars nazorati" belgisi, bloklash oynalari.

Boshqa oqimlardan faqat thread-safe metodlar (set_lesson, apply_lock, ...) chaqiriladi —
ular buyruqni navbatga qo'yadi, Tk esa `after()` orqali bajaradi.
"""
from __future__ import annotations

import logging
import queue
import sys
import threading
import tkinter as tk
from typing import Callable

log = logging.getLogger("agent.ui")

INDICATOR_TEXT = "Dars nazorati yoqilgan"
LOCK_TITLE = "Notebook bloklandi"
LOCK_SUBTITLE = "Ustoz ruxsat bergunicha kuting."
LOCK_BG = "#101216"


class _NoBlocker:
    def start(self) -> bool:
        return False

    def stop(self) -> None:
        pass


def work_area(root: tk.Tk) -> tuple[int, int, int, int]:
    """Asosiy monitorning ish maydoni (vazifalar paneli chiqarib tashlangan): left, top, right, bottom."""
    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes
            rect = wintypes.RECT()
            if ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rect), 0):
                return rect.left, rect.top, rect.right, rect.bottom
        except Exception:
            pass
    return 0, 0, root.winfo_screenwidth(), root.winfo_screenheight() - 60


class TkUI:
    def __init__(self, monitors: Callable[[], list[dict]] | None = None):
        self.root = tk.Tk()
        self.root.withdraw()
        self.root.title("Sinf nazorat")
        self._q: queue.Queue = queue.Queue()
        self._monitors = monitors or (lambda: [])
        self.indicator: tk.Toplevel | None = None
        self.lock_windows: list[tk.Toplevel] = []
        self.locked = False
        self.lesson = False
        self.connected = False
        self.name = ""
        self.enroll_window = None
        from .ui_share import ShareView
        self.share = ShareView(self.root, self._monitors, self.call)
        self.share_on = False      # ustoz ekrani ko'rsatilmoqda (boshqa oqimdan o'qiladi)
        self._enforcing = False
        self.root.after(100, self._drain)
        self.root.after(1500, self._keep_on_top)

    # ---------------------------------------------------------------- thread-safe API
    def call(self, fn: Callable, *args) -> None:
        self._q.put((fn, args))

    def set_lesson(self, active: bool) -> None:
        self.call(self._set_lesson, active)

    def apply_lock(self, locked: bool) -> None:
        self.call(self._apply_lock, locked)

    def set_connected(self, connected: bool) -> None:
        self.call(self._set_connected, connected)

    def set_name(self, name: str) -> None:
        self.call(setattr, self, "name", name)

    def set_share(self, active: bool) -> None:
        self.share_on = active
        self.call(self._set_share, active)

    def share_frame(self, jpeg: bytes) -> None:
        """Tarmoq oqimidan: dekodlash ishchi oqimda, ko'rsatish Tk oqimida."""
        if self.share_on:
            self.share.decoder.submit(jpeg)

    @property
    def share_windows(self) -> list:
        return self.share.windows

    def quit(self) -> None:
        self.call(self.root.quit)

    def run(self) -> None:
        self.root.mainloop()

    # ---------------------------------------------------------------- ichki
    def _drain(self) -> None:
        try:
            while True:
                fn, args = self._q.get_nowait()
                try:
                    fn(*args)
                except Exception:
                    log.exception("UI buyrug'i xatosi")
        except queue.Empty:
            pass
        self.root.after(100, self._drain)

    def _keep_on_top(self) -> None:
        """Belgi va bloklash oynalarini doim tepada ushlab turish."""
        try:
            if self.indicator is not None:
                self.indicator.attributes("-topmost", True)
                self.indicator.lift()
        except tk.TclError:
            self.indicator = None
        self.root.after(1500, self._keep_on_top)

    def _set_connected(self, connected: bool) -> None:
        self.connected = connected
        self._refresh_indicator()

    def _set_lesson(self, active: bool) -> None:
        self.lesson = active
        if active:
            self._show_indicator()
        else:
            self._hide_indicator()
            self._set_share(False)
            self._apply_lock(False)

    # ---------------------------------------------------------------- ustoz ekrani
    def _set_share(self, active: bool) -> None:
        self.share_on = active
        if active == self.share.active:
            return
        log.info("share=%s", active)
        if active:
            self.share.open()
        else:
            self.share.close()
        self._update_keyhook()
        self._enforce()

    # ---------------------------------------------------------------- belgi
    def _show_indicator(self) -> None:
        if self.indicator is not None:
            return
        win = tk.Toplevel(self.root)
        win.overrideredirect(True)          # sarlavha va yopish tugmasi yo'q
        win.attributes("-topmost", True)
        try:
            win.attributes("-alpha", 0.92)
        except tk.TclError:
            pass
        win.configure(bg="#1f1f1f")
        frame = tk.Frame(win, bg="#1f1f1f", padx=10, pady=6)
        frame.pack()
        dot = tk.Canvas(frame, width=14, height=14, bg="#1f1f1f", highlightthickness=0)
        dot.create_oval(1, 1, 13, 13, fill="#e53935", outline="#e53935")
        dot.pack(side="left", padx=(0, 8))
        self._indicator_label = tk.Label(frame, text=INDICATOR_TEXT, fg="white", bg="#1f1f1f",
                                         font=("Segoe UI", 10, "bold"))
        self._indicator_label.pack(side="left")
        win.update_idletasks()
        left, top, right, bottom = work_area(self.root)
        w, h = win.winfo_reqwidth(), win.winfo_reqheight()
        win.geometry(f"+{right - w - 12}+{bottom - h - 12}")
        win.protocol("WM_DELETE_WINDOW", lambda: None)  # yopib bo'lmaydi
        self.indicator = win
        self._refresh_indicator()

    def _refresh_indicator(self) -> None:
        if self.indicator is None:
            return
        text = INDICATOR_TEXT if self.connected else INDICATOR_TEXT + " (aloqa yo'q)"
        try:
            self._indicator_label.configure(text=text)
        except tk.TclError:
            pass

    def _hide_indicator(self) -> None:
        if self.indicator is not None:
            try:
                self.indicator.destroy()
            except tk.TclError:
                pass
            self.indicator = None

    # ---------------------------------------------------------------- bloklash
    def _apply_lock(self, locked: bool) -> None:
        if locked == self.locked:
            return
        self.locked = locked
        log.info("lock=%s", locked)
        if locked:
            self._show_lock()
        else:
            self._hide_lock()
        self._update_keyhook()
        self._enforce()

    def _update_keyhook(self) -> None:
        """Win, Alt+Tab, Alt+F4... bloklash yoki ustoz ekrani paytida ushlanadi."""
        need = self.locked or self.share.active
        hook = self._keyhook()
        if need and not getattr(hook, "active", False):
            hook.start()
        elif not need:
            hook.stop()

    def _keyhook(self):
        if not hasattr(self, "_blocker"):
            if sys.platform == "win32":
                from .windows.keyhook import KeyboardBlocker
                self._blocker = KeyboardBlocker()
            else:
                self._blocker = _NoBlocker()
        return self._blocker

    def _show_lock(self) -> None:
        self._hide_lock()
        monitors = []
        try:
            monitors = self._monitors()
        except Exception:
            log.exception("monitorlar ro'yxati olinmadi")
        if not monitors:
            monitors = [{"left": 0, "top": 0, "width": self.root.winfo_screenwidth(),
                         "height": self.root.winfo_screenheight()}]
        for i, m in enumerate(monitors):
            win = tk.Toplevel(self.root)
            win.overrideredirect(True)
            win.configure(bg=LOCK_BG, cursor="arrow")
            win.geometry(f"{m['width']}x{m['height']}+{m['left']}+{m['top']}")
            win.attributes("-topmost", True)
            win.protocol("WM_DELETE_WINDOW", lambda: None)
            box = tk.Frame(win, bg=LOCK_BG)
            box.place(relx=0.5, rely=0.5, anchor="center")
            icon = tk.Canvas(box, width=96, height=110, bg=LOCK_BG, highlightthickness=0)
            icon.create_arc(22, 6, 74, 70, start=0, extent=180, style="arc", outline="#e53935", width=10)
            icon.create_line(22, 38, 22, 52, fill="#e53935", width=10)
            icon.create_line(74, 38, 74, 52, fill="#e53935", width=10)
            icon.create_rectangle(8, 50, 88, 108, fill="#e53935", outline="#e53935")
            icon.create_oval(41, 66, 55, 80, fill=LOCK_BG, outline=LOCK_BG)
            icon.pack(pady=(0, 18))
            tk.Label(box, text=LOCK_TITLE, fg="white", bg=LOCK_BG, font=("Segoe UI", 34, "bold")).pack()
            tk.Label(box, text=LOCK_SUBTITLE, fg="#c9ced6", bg=LOCK_BG, font=("Segoe UI", 18)).pack(pady=(8, 0))
            if self.name and i == 0:
                tk.Label(box, text=self.name, fg="#7d8590", bg=LOCK_BG, font=("Segoe UI", 13)).pack(pady=(24, 0))
            for w in (win, box):
                w.bind("<Button>", lambda e: "break")
            self.lock_windows.append(win)

    def _enforce(self) -> None:
        """Fokusni qaytarib olish va doim tepada turish (har 300 ms).
        Tartib (pastdan): ustoz ekrani → bloklash → "Dars nazorati" belgisi."""
        active = (self.locked and self.lock_windows) or self.share.active
        if not active:
            self._enforcing = False
            return
        if not self._enforcing:
            self._enforcing = True
            self.root.after(300, self._enforce_tick)

    def _enforce_tick(self) -> None:
        if not ((self.locked and self.lock_windows) or self.share.active):
            self._enforcing = False
            return
        try:
            self.share.lift()
            for win in self.lock_windows:
                win.attributes("-topmost", True)
                win.lift()
            if self.indicator is not None:  # belgi har doim ko'rinib tursin
                self.indicator.lift()
            top = self.lock_windows[0] if self.lock_windows else (self.share.windows or [None])[0]
            if top is not None:
                top.focus_force()
        except tk.TclError:
            pass
        self.root.after(300, self._enforce_tick)

    def _hide_lock(self) -> None:
        for win in self.lock_windows:
            try:
                win.destroy()
            except tk.TclError:
                pass
        self.lock_windows = []

    # ---------------------------------------------------------------- ro'yxatdan o'tish
    def show_enroll(self, server: str, ask_server: bool, submit: Callable[[str, str, str], dict],
                    on_success: Callable[[dict, str], None], message: str = "") -> None:
        """submit(server, name, code) ishchi oqimda chaqiriladi; xato bo'lsa Exception(matn) tashlaydi."""
        if self.enroll_window is not None:
            return
        from .ui_enroll import EnrollWindow
        self.enroll_window = EnrollWindow(self, server, ask_server, submit, on_success,
                                          on_close=self.root.quit, message=message)  # yopilsa dastur chiqadi
