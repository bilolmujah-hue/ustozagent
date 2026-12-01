"""6-bosqich: ilova nazorati qoidalari (agent/policy.py) va Windows monitor."""
import sys

import pytest

from agent.policy import AlertDeduper, AppAlert, check_background, check_foreground, keyword_in
from server.db import DEFAULT_BLOCKLIST

BL = {"mode": "blocklist", "blocklist": list(DEFAULT_BLOCKLIST), "whitelist": []}
WL = {"mode": "whitelist", "blocklist": list(DEFAULT_BLOCKLIST), "whitelist": ["code", "chrome", "python"]}


@pytest.mark.parametrize("title,process,match", [
    ("Funny cats - YouTube - Google Chrome", "chrome.exe", "youtube"),
    ("Roblox", "RobloxPlayerBeta.exe", "roblox"),
    ("", "Telegram.exe", "telegram"),
    ("slither.io - Mozilla Firefox", "firefox.exe", ".io"),
    ("VK | Лента — Яндекс Браузер", "browser.exe", "vk"),
    ("vk.com/feed - Chrome", "chrome.exe", "vk"),
    ("Epic Games Launcher", "EpicGamesLauncher.exe", "epic games"),
])
def test_blocklist_matches(title, process, match):
    a = check_foreground(BL, title, process)
    assert a is not None and a.kind == "blocked" and a.match == match


@pytest.mark.parametrize("title,process", [
    ("Hujjat1 - Word", "WINWORD.EXE"),
    ("main.py - Visual Studio Code", "Code.exe"),
    ("Radio va audio darsi", "chrome.exe"),          # "radio" ichida ".io" yo'q, "audio" ham emas
    ("Ovkat retseptlari", "msedge.exe"),             # "vk" alohida so'z emas
    ("", ""),
])
def test_blocklist_no_false_positive(title, process):
    assert check_foreground(BL, title, process) is None


def test_short_keyword_boundaries():
    assert keyword_in("vk", "VK")
    assert keyword_in("vk", "vk.com")
    assert not keyword_in("vk", "vkus")
    assert keyword_in(".io", "krunker.io")
    assert not keyword_in(".io", "portfolio.ionic")
    assert keyword_in("steam", "steamwebhelper.exe")


def test_whitelist_mode():
    assert check_foreground(WL, "main.py - Visual Studio Code", "Code.exe") is None
    assert check_foreground(WL, "Python darslari - Google Chrome", "chrome.exe") is None
    assert check_foreground(WL, "", "explorer.exe") is None           # tizim jarayoni
    assert check_foreground(WL, "Sinf nazorat", "SinfNazorat.exe") is None
    a = check_foreground(WL, "Untitled - Notepad", "notepad.exe")
    assert a == AppAlert("not_allowed", "notepad.exe", "Untitled - Notepad", "notepad.exe")
    # ruxsat etilgan Chrome ichida ham YouTube taqiqlangan
    a = check_foreground(WL, "Music - YouTube - Google Chrome", "chrome.exe")
    assert a and a.kind == "blocked" and a.match == "youtube"
    # ustoz so'zning o'zini whitelistga qo'ysa — ruxsat
    wl = dict(WL, whitelist=WL["whitelist"] + ["telegram"])
    assert check_foreground(wl, "Telegram", "Telegram.exe") is None


def test_empty_whitelist_allows_only_system():
    wl = {"mode": "whitelist", "blocklist": [], "whitelist": []}
    assert check_foreground(wl, "", "explorer.exe") is None
    assert check_foreground(wl, "Untitled - Notepad", "notepad.exe").kind == "not_allowed"


def test_background():
    found = check_background(BL, ["svchost.exe", "steam.exe", "steamwebhelper.exe", "Discord.exe"],
                             ["YouTube - Chrome"])
    assert sorted(a.match for a in found) == ["discord", "steam", "youtube"]
    assert check_background(WL, ["notepad.exe"], ["x"]) == []  # whitelist rejimida fon tekshirilmaydi


def test_alert_message_shape():
    a = check_foreground(BL, "x" * 500 + " youtube", "chrome.exe")
    m = a.message()
    assert m["type"] == "alert" and m["kind"] == "blocked" and len(m["title"]) == 200


def test_deduper():
    t = [0.0]
    d = AlertDeduper(clock=lambda: t[0])
    a = AppAlert("blocked", "youtube", "YouTube", "chrome.exe")
    b = AppAlert("blocked", "youtube", "YouTube - boshqa video", "msedge.exe")
    assert d.accept(a)
    assert not d.accept(b)  # bir xil so'z — 60 s ichida takrorlanmaydi
    assert d.accept(AppAlert("blocked", "roblox", "", "Roblox.exe"))
    t[0] = 61
    assert d.accept(a)
    d.reset()
    assert d.accept(a)


@pytest.mark.skipif(sys.platform != "win32", reason="faqat Windows")
def test_windows_apps_smoke():
    from agent.windows.apps import WindowsApps
    apps = WindowsApps()
    fg = apps.foreground()
    assert fg is None or (isinstance(fg[0], str) and isinstance(fg[1], str))
    procs, titles = apps.background()
    assert any(p.lower() == "explorer.exe" for p in procs) or procs
    assert isinstance(titles, list)
