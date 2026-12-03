"""Tkinter UI (asosiy oqimda): ro'yxatdan o'tish oynasi, tray ikonkasi (yoki zaxira "Dars nazorati" belgisi),
bloklash oynalari.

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

from PIL import Image, ImageChops, ImageDraw, ImageTk

from . import ui_theme as th

INDICATOR_TEXT = "Dars nazorati yoqilgan"
LOCK_TITLE = "Notebook bloklandi"
LOCK_SUBTITLE = "Ustoz ruxsat bergunicha biroz kuting."
LOCK_NOTE = "Bu vaqtinchalik — ishingiz saqlanib qoladi."
LOCK_BG = th.LOCK["bg"]
INDICATOR_KEY = "#010203"  # Windows: shu rang shaffof (yumaloq burchaklar uchun)
DRAIN_MS = 30  # boshqa oqimlardan kelgan buyruqlar navbati shu oraliqda o'qiladi (ustoz ekrani tez ochilsin)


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
        from .tray import Tray
        self.tray = Tray()  # dars holati soat yonidagi ikonkada; ishlamasa — ekrandagi belgi (zaxira)
        self.tray.start()
        self.root.after(DRAIN_MS, self._drain)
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

    def set_share_shown_callback(self, cb) -> None:
        self.share.on_first_frame = cb

    def share_frame(self, jpeg: bytes) -> None:
        """Tarmoq oqimidan: dekodlash ishchi oqimda, ko'rsatish Tk oqimida."""
        if self.share_on:
            self.share.decoder.submit(jpeg)

    @property
    def share_windows(self) -> list:
        return self.share.windows

    def quit(self) -> None:
        self.tray.stop()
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
        self.root.after(DRAIN_MS, self._drain)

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
        self.tray.update(self.lesson, connected)
        self._refresh_indicator()

    def _set_lesson(self, active: bool) -> None:
        self.lesson = active
        self.tray.update(active, self.connected)
        if active:
            if not self.tray.available:  # tray yo'q (Mac / explorer ishlamayapti) — shaffoflik uchun ekrandagi belgi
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
        """ZAXIRA (tray ishlamasa): pastki o'ng burchakda doim tepadagi "Dars nazorati yoqilgan" belgisi."""
        if self.indicator is not None:
            return
        log.info("tray yo'q — ekrandagi zaxira belgi ko'rsatildi")
        win = tk.Toplevel(self.root)
        win.overrideredirect(True)          # sarlavha va yopish tugmasi yo'q
        win.attributes("-topmost", True)
        win.configure(bg=INDICATOR_KEY)
        try:
            win.attributes("-transparentcolor", INDICATOR_KEY)
        except tk.TclError:
            win.configure(bg="#14171E")
        win.protocol("WM_DELETE_WINDOW", lambda: None)  # yopib bo'lmaydi
        self.indicator = win
        self._indicator_canvas = tk.Canvas(win, bg=INDICATOR_KEY, highlightthickness=0, bd=0)
        self._indicator_canvas.pack()
        self._indicator_pulse = 0
        self._draw_indicator()
        self.root.after(900, self._pulse_indicator)

    def _draw_indicator(self) -> None:
        win, c = self.indicator, self._indicator_canvas
        if win is None:
            return
        s = th.ui_scale(self.root)
        fam, _ = th.font_family(self.root)
        font, font2 = (fam, 10, "bold"), (fam, 10)
        extra = "" if self.connected else "  ·  aloqa yo'q"
        c.delete("all")
        t1 = c.create_text(0, 0, text=INDICATOR_TEXT, font=font, anchor="nw")
        t2 = c.create_text(0, 0, text=extra, font=font2, anchor="nw")
        w1 = c.bbox(t1)[2] - c.bbox(t1)[0]
        w2 = (c.bbox(t2)[2] - c.bbox(t2)[0]) if extra else 0
        c.delete("all")
        h, pad, dot = round(34 * s), round(14 * s), round(10 * s)
        w = pad + dot + round(9 * s) + w1 + w2 + pad
        self._ind_imgs = {
            "bg": ImageTk.PhotoImage(th.rounded(w, h, h // 2, "#14171E", INDICATOR_KEY, "#2C3242", 1)),
            "on": ImageTk.PhotoImage(_dot_image(dot, "#F04438", "#14171E", glow=True)),
            "off": ImageTk.PhotoImage(_dot_image(dot, "#B9323A", "#14171E", glow=False)),
        }
        c.configure(width=w, height=h)
        c.create_image(0, 0, anchor="nw", image=self._ind_imgs["bg"])
        self._ind_dot = c.create_image(pad, h // 2, anchor="w", image=self._ind_imgs["on"])
        x = pad + dot + round(9 * s)
        c.create_text(x, h // 2, anchor="w", text=INDICATOR_TEXT, font=font, fill="#ECEEF2")
        if extra:
            c.create_text(x + w1, h // 2, anchor="w", text=extra, font=font2, fill="#FDB022")
        win.update_idletasks()
        left, top, right, bottom = work_area(self.root)
        margin = round(14 * s)
        win.geometry(f"{w}x{h}+{right - w - margin}+{bottom - h - margin}")

    def _pulse_indicator(self) -> None:
        if self.indicator is None:
            return
        try:
            self._indicator_pulse ^= 1
            self._indicator_canvas.itemconfigure(self._ind_dot, image=self._ind_imgs["on" if self._indicator_pulse == 0 else "off"])
        except (tk.TclError, AttributeError):
            pass
        self.root.after(900, self._pulse_indicator)

    def _refresh_indicator(self) -> None:
        if self.indicator is None:
            return
        try:
            self._draw_indicator()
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
        """Tinch, qo'rqitmaydigan bloklash ekrani (har monitorda): yumshoq nur, qulf belgisi, qisqa matn."""
        self._hide_lock()
        monitors = []
        try:
            monitors = self._monitors()
        except Exception:
            log.exception("monitorlar ro'yxati olinmadi")
        if not monitors:
            monitors = [{"left": 0, "top": 0, "width": self.root.winfo_screenwidth(),
                         "height": self.root.winfo_screenheight()}]
        s = th.ui_scale(self.root)
        fam, disp = th.font_family(self.root)
        L = th.LOCK
        self._lock_imgs = []
        for i, m in enumerate(monitors):
            w, h = int(m["width"]), int(m["height"])
            win = tk.Toplevel(self.root)
            win.overrideredirect(True)
            win.configure(bg=LOCK_BG, cursor="arrow")
            win.geometry(f"{w}x{h}+{m['left']}+{m['top']}")
            win.attributes("-topmost", True)
            win.protocol("WM_DELETE_WINDOW", lambda: None)
            c = tk.Canvas(win, width=w, height=h, bg=LOCK_BG, highlightthickness=0, bd=0)
            c.pack(fill="both", expand=True)
            cx, cy = w // 2, int(h * 0.44)
            bg = ImageTk.PhotoImage(_lock_background(w, h, cx, cy, s))
            self._lock_imgs.append(bg)
            c.create_image(0, 0, anchor="nw", image=bg)
            c.create_text(cx, cy + round(96 * s), text=LOCK_TITLE, fill=L["title"], font=(disp, 30, "bold"))
            c.create_text(cx, cy + round(146 * s), text=LOCK_SUBTITLE, fill=L["text"], font=(fam, 15))
            c.create_text(cx, cy + round(176 * s), text=LOCK_NOTE, fill=L["muted"], font=(fam, 12))
            if i == 0:
                label = (self.name + "  ·  " if self.name else "") + "Sinf nazorat"
                ph = round(34 * s)
                t = c.create_text(0, 0, text=label, font=(fam, 10))
                tw = c.bbox(t)[2] - c.bbox(t)[0]
                c.delete(t)
                pw = tw + round(32 * s)
                pill = ImageTk.PhotoImage(th.rounded(pw, ph, ph // 2, L["pill"], LOCK_BG, "#222B47", 1))
                self._lock_imgs.append(pill)
                py = h - round(56 * s)
                c.create_image(cx, py, image=pill)
                c.create_text(cx, py, text=label, fill=L["text"], font=(fam, 10))
            for widget in (win, c):
                widget.bind("<Button>", lambda e: "break")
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
                    on_success: Callable[[dict, str], None], message: str = "", code: str = "") -> None:
        """submit(server, name, code) ishchi oqimda chaqiriladi; xato bo'lsa Exception(matn) tashlaydi."""
        if self.enroll_window is not None:
            return
        from .ui_enroll import EnrollWindow
        self.enroll_window = EnrollWindow(self, server, ask_server, submit, on_success,
                                          on_close=self.root.quit, message=message, code=code)  # yopilsa chiqadi


def _dot_image(size: int, color: str, bg: str, glow: bool) -> Image.Image:
    """"Jonli" qizil nuqta (yonib-o'chadi): glow=True — atrofida yumshoq halqa."""
    k = th.SS
    img = Image.new("RGB", (size * k, size * k), th._rgb(bg))
    d = ImageDraw.Draw(img)
    if glow:
        d.ellipse([0, 0, size * k - 1, size * k - 1], fill=tuple((a + b) // 2 for a, b in zip(th._rgb(color), th._rgb(bg))))
    inset = size * k * 0.18
    d.ellipse([inset, inset, size * k - inset, size * k - inset], fill=th._rgb(color))
    return img.resize((size, size), Image.LANCZOS)


def _lock_background(w: int, h: int, cx: int, cy: int, s: float) -> Image.Image:
    """Markazda yumshoq ko'k nur + halqali qulf belgisi. Burchaklar toza fon rangida (test shuni tekshiradi)."""
    L = th.LOCK
    small_w, small_h = max(64, w // 8), max(36, h // 8)
    bg, glow = th._rgb(L["bg"]), th._rgb(L["glow"])
    img = Image.new("RGB", (small_w, small_h), bg)
    px = img.load()
    r = 0.42 * h / 8
    scx, scy = cx / 8, cy / 8
    for y in range(small_h):
        for x in range(small_w):
            dd = ((x - scx) ** 2 + (y - scy) ** 2) ** 0.5 / r
            if dd < 1:
                t = (1 - dd) ** 2
                px[x, y] = tuple(round(b + (g - b) * t) for b, g in zip(bg, glow))
    img = img.resize((w, h), Image.BICUBIC)
    # dithering: 8 bitli yumshoq gradientdagi halqalar (banding) ko'rinmasin; burchaklar (nursiz) toza qoladi
    noise = Image.effect_noise((w, h), 2.2).convert("RGB")
    dithered = ImageChops.add(img, noise, 1.0, -128)
    glow_mask = ImageChops.difference(img, Image.new("RGB", (w, h), bg)).convert("L").point(lambda v: 255 if v else 0)
    img = Image.composite(dithered, img, glow_mask)
    size = round(112 * s)
    badge = Image.new("RGB", (size * th.SS, size * th.SS), (0, 0, 0))
    mask = Image.new("L", badge.size, 0)
    ImageDraw.Draw(mask).ellipse([0, 0, badge.width - 1, badge.height - 1], fill=255)
    d = ImageDraw.Draw(badge)
    d.ellipse([0, 0, badge.width - 1, badge.height - 1], fill=th._rgb(L["pill"]), outline=th._rgb(L["ring"]),
              width=round(2 * s * th.SS))
    badge = badge.resize((size, size), Image.LANCZOS)
    mask = mask.resize((size, size), Image.LANCZOS)
    img.paste(badge, (cx - size // 2, cy - size // 2), mask)
    ic = round(46 * s)
    icon = th.icon("lock", ic, L["icon"], L["pill"], 2.0)
    img.paste(icon, (cx - ic // 2, cy - ic // 2))
    return img
