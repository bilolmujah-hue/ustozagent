""""Ustoz ekrani" oynasi: to'liq ekranli, doim tepada, o'quvchi yopa olmaydi (bloklashdagi kabi himoya).

Kadrlar (JPEG) tarmoq oqimidan keladi; dekodlash va monitor o'lchamiga moslash alohida ishchi oqimda
(faqat eng oxirgi kadr — sekin notebook navbat to'plamaydi). Tk faqat tayyor rasmni qo'yadi.
Hech narsa diskka yozilmaydi.
"""
from __future__ import annotations

import io
import logging
import threading
import tkinter as tk
from typing import Callable

from PIL import Image, ImageTk

from . import ui_theme as th

log = logging.getLogger("agent.share")

SHARE_BG = "#05070B"
LABEL_TEXT = "Ustoz ekrani"
WAITING_TEXT = "Ustoz ekrani yuklanmoqda…"


def fit(img: Image.Image, w: int, h: int) -> Image.Image:
    """Nisbatni saqlab (contain) monitor o'lchamiga moslash."""
    k = min(w / img.width, h / img.height)
    size = (max(1, round(img.width * k)), max(1, round(img.height * k)))
    if size == img.size:
        return img
    return img.resize(size, Image.LANCZOS if k < 1 else Image.BICUBIC)


class ShareDecoder:
    """Ishchi oqim: JPEG → PIL → har monitor uchun moslangan rasm. Faqat eng oxirgi kadr ishlanadi."""

    def __init__(self, deliver: Callable[[list[Image.Image]], None]):
        self._deliver = deliver
        self._cv = threading.Condition()
        self._data: bytes | None = None
        self._sizes: list[tuple[int, int]] = []
        self._thread: threading.Thread | None = None
        self.dropped = 0

    def set_sizes(self, sizes: list[tuple[int, int]]) -> None:
        """Oyna ochilganda. Oldinroq kelgan kadr kutib turgan bo'lsa — darhol ishlanadi."""
        with self._cv:
            self._sizes = list(sizes)
            self._cv.notify()

    def submit(self, jpeg: bytes) -> None:
        with self._cv:
            if self._data is not None:
                self.dropped += 1
            self._data = jpeg
            self._cv.notify()
            if self._thread is None:
                self._thread = threading.Thread(target=self._run, name="share-decode", daemon=True)
                self._thread.start()

    def clear(self) -> None:
        with self._cv:
            self._data = None
            self._sizes = []

    def _run(self) -> None:
        while True:
            with self._cv:
                # Oyna hali ochilmagan bo'lsa (o'lchamlar yo'q) kadr TASHLANMAYDI — set_sizes ni kutadi.
                # Aks holda birinchi kadr yo'qolib, ustoz ekrani qimirlamaguncha o'quvchi "yuklanmoqda" ni ko'radi.
                while self._data is None or not self._sizes:
                    self._cv.wait()
                data, self._data, sizes = self._data, None, list(self._sizes)
            try:
                with Image.open(io.BytesIO(data)) as im:
                    im.draft("RGB", (max(w for w, _ in sizes), max(h for _, h in sizes)))
                    img = im.convert("RGB")
                self._deliver([fit(img, w, h) for w, h in sizes])
            except Exception:
                log.exception("ustoz ekrani kadri ochilmadi")


class ShareView:
    """Har monitor uchun bitta oyna. TkUI asosiy oqimidan boshqariladi."""

    def __init__(self, root: tk.Tk, monitors: Callable[[], list[dict]], call: Callable):
        self.root, self._monitors, self._call = root, monitors, call
        self.windows: list[tk.Toplevel] = []
        self._canvases: list[tuple[tk.Canvas, int, int]] = []  # (canvas, image item, waiting item)
        self._photos: list[ImageTk.PhotoImage] = []
        self._static: list = []
        self.frames_shown = 0
        self.on_first_frame: Callable[[], None] | None = None  # birinchi kadr ko'rsatildi (kechikish o'lchovi)
        self.decoder = ShareDecoder(lambda imgs: self._call(self.show_images, imgs))

    @property
    def active(self) -> bool:
        return bool(self.windows)

    def open(self) -> None:
        if self.windows:
            return
        self.frames_shown = 0
        monitors = []
        try:
            monitors = self._monitors()
        except Exception:
            log.exception("monitorlar ro'yxati olinmadi")
        if not monitors:
            monitors = [{"left": 0, "top": 0, "width": self.root.winfo_screenwidth(),
                         "height": self.root.winfo_screenheight()}]
        s = th.ui_scale(self.root)
        fam, _ = th.font_family(self.root)
        sizes = []
        for m in monitors:
            w, h = int(m["width"]), int(m["height"])
            win = tk.Toplevel(self.root)
            win.overrideredirect(True)
            win.configure(bg=SHARE_BG, cursor="arrow")
            win.geometry(f"{w}x{h}+{m['left']}+{m['top']}")
            win.attributes("-topmost", True)
            win.protocol("WM_DELETE_WINDOW", lambda: None)  # yopib bo'lmaydi
            c = tk.Canvas(win, width=w, height=h, bg=SHARE_BG, highlightthickness=0, bd=0)
            c.pack(fill="both", expand=True)
            img_item = c.create_image(w // 2, h // 2, anchor="center")
            waiting = c.create_text(w // 2, h // 2, text=WAITING_TEXT, fill="#8A93A6", font=(fam, 16))
            self._draw_label(c, w, s, fam)
            for widget in (win, c):
                widget.bind("<Button>", lambda e: "break")
            self.windows.append(win)
            self._canvases.append((c, img_item, waiting))
            sizes.append((w, h))
        self.decoder.set_sizes(sizes)

    def _draw_label(self, c: tk.Canvas, w: int, s: float, fam: str) -> None:
        """Tepada kichik "Ustoz ekrani" yorlig'i (ikon + matn, yumaloq fon)."""
        ph, ic = round(32 * s), round(16 * s)
        font = (fam, 10, "bold")
        tw = c.create_text(0, 0, text=LABEL_TEXT, font=font)
        x0, _, x1, _ = c.bbox(tw)
        c.delete(tw)
        pw = round(12 * s) + ic + round(8 * s) + (x1 - x0) + round(14 * s)
        bg = ImageTk.PhotoImage(th.rounded(pw, ph, ph // 2, "#151A24", SHARE_BG, "#2A3142", 1))
        icon = ImageTk.PhotoImage(th.icon("cast", ic, "#8EA2FF", "#151A24", 2.2))
        self._static += [bg, icon]
        left, top = (w - pw) // 2, round(14 * s)
        c.create_image(left, top, anchor="nw", image=bg, tags=("label",))
        c.create_image(left + round(12 * s), top + ph // 2, anchor="w", image=icon, tags=("label",))
        c.create_text(left + round(12 * s) + ic + round(8 * s), top + ph // 2, anchor="w", text=LABEL_TEXT,
                      fill="#E6E9F0", font=font, tags=("label",))

    def show_images(self, images: list[Image.Image]) -> None:
        if not self.windows or len(images) != len(self._canvases):
            return
        photos = []
        for (c, item, waiting), img in zip(self._canvases, images):
            photo = ImageTk.PhotoImage(img)
            c.itemconfigure(item, image=photo)
            c.itemconfigure(waiting, state="hidden")
            c.tag_raise("label")
            photos.append(photo)
        self._photos = photos  # eskilari GC bilan bo'shaydi
        self.frames_shown += 1
        if self.frames_shown == 1 and self.on_first_frame:
            try:
                self.root.update_idletasks()  # rasm haqiqatan chizilsin, keyin xabar beramiz
                self.on_first_frame()
            except Exception:
                log.exception("on_first_frame")

    def lift(self) -> None:
        for win in self.windows:
            win.attributes("-topmost", True)
            win.lift()

    def close(self) -> None:
        self.decoder.clear()
        for win in self.windows:
            try:
                win.destroy()
            except tk.TclError:
                pass
        self.windows, self._canvases, self._photos, self._static = [], [], [], []
