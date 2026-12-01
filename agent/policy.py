"""Ilova nazorati qoidalari (platformaga bog'liq emas — testlanadi).

* blocklist: ro'yxatdagi so'z oyna sarlavhasida yoki jarayon nomida bo'lsa (katta-kichik harfga qaramay) → alert.
* whitelist: faol oyna ruxsat etilganlardan (yoki tizim jarayonlaridan) bo'lmasa → alert.
* Bir xil alert 60 soniya ichida qayta yuborilmaydi (AlertDeduper).
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass
from functools import lru_cache

DEDUPE_S = 60.0

# Doim ruxsat etilgan tizim jarayonlari (whitelist rejimida ham alert bermaydi)
SYSTEM_PROCESSES = frozenset({
    "explorer.exe", "sinfnazorat.exe", "shellexperiencehost.exe", "startmenuexperiencehost.exe",
    "searchhost.exe", "searchapp.exe", "searchui.exe", "lockapp.exe", "logonui.exe", "textinputhost.exe",
    "applicationframehost.exe", "systemsettings.exe", "dwm.exe", "csrss.exe", "winlogon.exe",
    "consent.exe", "credentialuibroker.exe", "rundll32.exe", "taskmgr.exe", "sihost.exe",
    "ctfmon.exe", "openwith.exe", "pickerhost.exe", "useroobebroker.exe", "shellhost.exe",
    "widgets.exe", "notificationcenter.exe",
    # macOS (9-bosqich)
    "finder", "dock", "systemuiserver", "loginwindow", "controlcenter", "notificationcenter",
})


@dataclass(frozen=True)
class AppAlert:
    kind: str      # "blocked" | "not_allowed"
    match: str     # mos kelgan so'z (blocked) yoki jarayon nomi (not_allowed)
    title: str
    process: str

    def message(self) -> dict:
        return {"type": "alert", "kind": self.kind, "match": self.match,
                "title": self.title[:200], "process": self.process[:100]}

    @property
    def key(self) -> tuple[str, str]:
        return self.kind, (self.match or self.process).lower()


@lru_cache(maxsize=512)
def _pattern(keyword: str) -> re.Pattern:
    """Qisqa so'zlar (≤3 harf, masalan "vk", ".io") faqat alohida so'z sifatida mos keladi —
    "vkus" yoki "radio" kabi tasodifiy mos kelishlar bo'lmasin. Uzunlari oddiy substring
    ("roblox" → "RobloxPlayerBeta.exe")."""
    kw = re.escape(keyword)
    if len(keyword) > 3:
        return re.compile(kw)
    left = r"(?<!\w)" if keyword[0].isalnum() else ""
    right = r"(?!\w)" if keyword[-1].isalnum() else ""
    return re.compile(left + kw + right)


def keyword_in(keyword: str, text: str) -> bool:
    keyword = keyword.strip().lower()
    return bool(keyword) and bool(_pattern(keyword).search(text.lower()))


def find_blocked(blocklist: list[str], *texts: str) -> str | None:
    """Matnlardan birida blocklist so'zi bo'lsa — o'sha so'zni qaytaradi."""
    for kw in blocklist:
        for text in texts:
            if text and keyword_in(kw, text):
                return kw.strip().lower()
    return None


def is_system(process: str) -> bool:
    return process.strip().lower() in SYSTEM_PROCESSES


def check_foreground(policy: dict, title: str, process: str) -> AppAlert | None:
    """Faol oynani tekshiradi."""
    title, process = (title or "").strip(), (process or "").strip()
    if not title and not process:
        return None
    blocklist = policy.get("blocklist") or []
    if policy.get("mode") == "whitelist":
        allowed = policy.get("whitelist") or []
        # whitelist rejimida ham aniq taqiqlangan so'z (masalan, ruxsat etilgan Chrome ichida YouTube)
        # alert beradi — agar ustoz shu so'zning o'zini whitelistga qo'ymagan bo'lsa
        kw = find_blocked([b for b in blocklist if b.strip().lower() not in allowed], title, process)
        if kw:
            return AppAlert("blocked", kw, title, process)
        if not process or is_system(process):
            return None
        if find_blocked(allowed, process, title):
            return None  # bo'sh whitelist = faqat tizim jarayonlari ruxsat (panel buni ogohlantiradi)
        return AppAlert("not_allowed", process.lower(), title, process)
    kw = find_blocked(blocklist, title, process)
    return AppAlert("blocked", kw, title, process) if kw else None


def check_background(policy: dict, processes: list[str], titles: list[str]) -> list[AppAlert]:
    """Fondagi jarayonlar va ko'rinib turgan (faol bo'lmagan) oynalar — faqat blocklist bo'yicha.
    Whitelist rejimida fon tekshirilmaydi (fonda yuzlab tizim jarayoni bor)."""
    if policy.get("mode") == "whitelist":
        return []
    blocklist = policy.get("blocklist") or []
    found: dict[str, AppAlert] = {}
    for proc in processes:
        kw = find_blocked(blocklist, proc)
        if kw and kw not in found:
            found[kw] = AppAlert("blocked", kw, "", proc)
    for title in titles:
        kw = find_blocked(blocklist, title)
        if kw and kw not in found:
            found[kw] = AppAlert("blocked", kw, title, "")
    return list(found.values())


class AlertDeduper:
    """Bir xil alert (kind + match) 60 s ichida faqat bir marta o'tadi."""

    def __init__(self, window_s: float = DEDUPE_S, clock=time.monotonic):
        self.window_s, self.clock = window_s, clock
        self.last: dict[tuple, float] = {}

    def accept(self, alert: AppAlert) -> bool:
        now = self.clock()
        t = self.last.get(alert.key)
        if t is not None and now - t < self.window_s:
            return False
        self.last[alert.key] = now
        if len(self.last) > 500:
            self.last = {k: v for k, v in self.last.items() if now - v < self.window_s}
        return True

    def reset(self) -> None:
        self.last.clear()
