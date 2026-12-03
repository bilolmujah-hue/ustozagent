"""Tray ikonkasi: ekrandagi "Dars nazorati yoqilgan" yozuvi o'rniga (shaffoflik saqlanadi)."""
import sys

import pytest

from agent import tray as T


class FakeIcon:
    def __init__(self):
        self.icon = None
        self.title = ""
        self.notes: list[tuple[str, str]] = []

    def notify(self, message, title=None):
        self.notes.append((title, message))

    def stop(self):
        pass


def _tray():
    t = T.Tray()
    t._icon, t.available = FakeIcon(), True
    return t


def test_tooltip_texts():
    assert T.tooltip(True, True) == T.TIP_LESSON
    assert "ustoz ekraningizni" in T.tooltip(True, True)
    assert T.tooltip(False, True) == T.TIP_IDLE
    assert T.tooltip(True, False).endswith("aloqa yo'q")
    assert all(len(T.tooltip(a, b)) < 128 for a in (True, False) for b in (True, False))


def test_icon_colors():
    c = T.ICON_SIZE // 2
    assert T.icon_image(True, True).getpixel((c, c))[:3] == T.RED
    assert T.icon_image(False, True).getpixel((c, c))[:3] == T.GREY
    off = T.icon_image(True, False)
    assert off.getpixel((T.ICON_SIZE - 6, T.ICON_SIZE - 6))[:3] == T.AMBER  # aloqa yo'q — sariq nuqta
    assert T.icon_image(True, True).getpixel((T.ICON_SIZE - 6, T.ICON_SIZE - 6))[:3] != T.AMBER


def test_notify_once_per_lesson_start():
    t = _tray()
    t.update(False, True)
    t.update(True, True)       # dars boshlandi → bitta bildirishnoma
    t.update(True, False)      # aloqa uzildi — yangi bildirishnoma yo'q
    t.update(True, True)
    assert t._icon.notes == [(T.NOTIFY_TITLE, T.NOTIFY_TEXT)]
    assert t._icon.title == T.TIP_LESSON
    t.update(False, True)      # dars tugadi
    assert t._icon.title == T.TIP_IDLE
    t.update(True, True)       # keyingi dars — yana bitta
    assert len(t._icon.notes) == 2


def test_no_tray_off_windows(monkeypatch):
    monkeypatch.setattr(sys, "platform", "darwin")
    t = T.Tray()
    assert t.start() is False and not t.available
    t.update(True, True)  # yiqilmaydi
    t.stop()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows tray")
def test_real_tray_starts_and_stops():
    t = T.Tray()
    assert t.start() is True
    t.update(False, False)  # darsdan tashqari: bildirishnomasiz
    assert t.notified == 0
    t.stop()
