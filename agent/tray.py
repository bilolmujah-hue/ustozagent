"""Tray ikonkasi (soat yonidagi bildirishnoma maydoni): agent ishlayotgani va dars nazorati holati.

Ekrandagi "Dars nazorati yoqilgan" yozuvi o'rniga (o'quvchilarni bezovta qilardi). Shaffoflik uchun:
- ikonka doim turadi: dars paytida qizil, darsdan tashqari kulrang, aloqa yo'q bo'lsa sariq nuqta qo'shiladi;
- ustiga sichqoncha olib borilsa — holat matni;
- dars boshlanganda Windows bitta bildirishnoma ko'rsatadi.
Tray ishga tushmasa (`available` False) — UI eski ekrandagi belgini ko'rsatadi.
Hozircha faqat Windows (pystray, ctypes). Boshqa OS da import vaqtida yiqilmaydi.
"""
from __future__ import annotations

import logging
import sys
import threading

from PIL import Image, ImageDraw

log = logging.getLogger("agent.tray")

APP_TITLE = "Sinf nazorat"
TIP_LESSON = "Dars nazorati yoqilgan — ustoz ekraningizni ko'rishi mumkin"
TIP_IDLE = "Sinf nazorat — hozir dars yo'q"
TIP_OFFLINE = " · aloqa yo'q"
NOTIFY_TITLE = "Dars nazorati yoqildi"
NOTIFY_TEXT = "Dars davomida ustoz ekraningizni ko'rishi mumkin. Holat — soat yonidagi qizil belgida."

RED, GREY, AMBER = (240, 68, 56), (140, 146, 158), (253, 176, 34)
ICON_SIZE = 64


def tooltip(lesson: bool, connected: bool) -> str:
    text = TIP_LESSON if lesson else TIP_IDLE
    if not connected:
        text += TIP_OFFLINE
    return text[:127]  # Windows tooltip chegarasi: 128 belgi


def icon_image(lesson: bool, connected: bool, size: int = ICON_SIZE) -> Image.Image:
    """Yumaloq belgi (Pillow, xotirada). Dars — qizil, aks holda kulrang; aloqa yo'q — sariq nuqta."""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    m = size // 10
    d.ellipse((m, m, size - m, size - m), fill=(20, 23, 30, 255))
    r = size // 4
    c = size // 2
    d.ellipse((c - r, c - r, c + r, c + r), fill=(*(RED if lesson else GREY), 255))
    if not connected:
        k = size // 3
        d.ellipse((size - k, size - k, size, size), fill=(*AMBER, 255), outline=(20, 23, 30, 255), width=max(1, size // 32))
    return img


class Tray:
    def __init__(self) -> None:
        self._icon = None
        self._thread: threading.Thread | None = None
        self.lesson = False
        self.connected = False
        self.available = False
        self.notified = 0  # ko'rsatilgan bildirishnomalar (testlar uchun)

    def start(self) -> bool:
        """Ikonkani alohida oqimda ishga tushiradi. False — tray yo'q (UI ekrandagi belgiga o'tadi)."""
        if sys.platform != "win32":
            return False
        try:
            import pystray
            menu = pystray.Menu(pystray.MenuItem(lambda _i: tooltip(self.lesson, self.connected), None, enabled=False))
            self._icon = pystray.Icon("SinfNazorat", icon_image(False, False), tooltip(False, False), menu)
            self._thread = threading.Thread(target=self._run, name="tray", daemon=True)
            self._thread.start()
            self.available = True
            log.info("tray ikonkasi ishga tushdi")
        except Exception:
            log.exception("tray ikonkasi ishga tushmadi — ekrandagi belgi ishlatiladi")
            self._icon, self.available = None, False
        return self.available

    def _run(self) -> None:
        try:
            self._icon.run()
        except Exception:
            log.exception("tray oqimi to'xtadi")
            self.available = False

    def update(self, lesson: bool, connected: bool) -> None:
        started = lesson and not self.lesson
        self.lesson, self.connected = lesson, connected
        icon = self._icon
        if icon is None:
            return
        try:
            icon.icon = icon_image(lesson, connected)
            icon.title = tooltip(lesson, connected)
            if started:
                icon.notify(NOTIFY_TEXT, NOTIFY_TITLE)
                self.notified += 1
                log.info("tray: dars boshlandi — bildirishnoma (ikonka ko'rinadi=%s)", getattr(icon, "visible", "?"))
        except Exception:
            log.exception("tray yangilanmadi")

    def stop(self) -> None:
        icon, self._icon = self._icon, None
        if icon is not None:
            try:
                icon.stop()
            except Exception:
                pass
