"""Agent .exe ni o'quvchilarga tarqatish: /download.

Repo private, shuning uchun server oxirgi GitHub Release dagi `SinfNazorat.exe` ni GITHUB_TOKEN
(fine-grained, faqat shu repo, Contents: Read-only) bilan olib, Volume da keshlaydi
(DATABASE_PATH yonidagi `agent/` papka). Release ma'lumoti 10 daqiqada bir marta tekshiriladi;
GitHub javob bermasa — keshdagi oxirgi versiya beriladi.
"""
from __future__ import annotations

import asyncio
import io
import logging
import os
import re
import time
from dataclasses import dataclass
from pathlib import Path

import httpx

from .config import Settings

log = logging.getLogger(__name__)

ASSET_NAME = "SinfNazorat.exe"
CHECK_EVERY_S = 600
MAX_EXE_BYTES = 80 * 1024 * 1024
API = "https://api.github.com"


@dataclass
class CachedExe:
    path: Path
    tag: str
    size: int


class AgentDownloads:
    def __init__(self, settings: Settings, cache_dir: Path, transport: httpx.AsyncBaseTransport | None = None,
                 clock=time.monotonic):
        self.settings, self.cache_dir, self.transport, self.clock = settings, cache_dir, transport, clock
        self.current: CachedExe | None = None
        self.checked_at: float | None = None
        self.last_error = ""
        self._lock = asyncio.Lock()

    @property
    def configured(self) -> bool:
        return bool(self.settings.github_token and self.settings.github_repo)

    def _client(self) -> httpx.AsyncClient:
        headers = {"Authorization": f"Bearer {self.settings.github_token}",
                   "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28",
                   "User-Agent": "sinf-nazorat-server"}
        # httpx boshqa hostga redirectda Authorization ni yubormaydi (asset S3 ga yo'naltiriladi)
        return httpx.AsyncClient(headers=headers, timeout=httpx.Timeout(30, read=120),
                                 follow_redirects=True, transport=self.transport)

    def _from_disk(self) -> CachedExe | None:
        """Server qayta ishga tushganda Volume dagi keshdan foydalanish."""
        files = sorted(self.cache_dir.glob("SinfNazorat-*.exe"), key=lambda p: p.stat().st_mtime, reverse=True)
        if not files:
            return None
        p = files[0]
        return CachedExe(p, p.stem.removeprefix("SinfNazorat-"), p.stat().st_size)

    async def latest(self) -> CachedExe | None:
        async with self._lock:
            if self.current is None:
                self.current = self._from_disk()
            due = self.checked_at is None or self.clock() - self.checked_at >= CHECK_EVERY_S
            if self.configured and (due or self.current is None):
                self.checked_at = self.clock()
                try:
                    await self._refresh()
                    self.last_error = ""
                except Exception as e:  # GitHub/tarmoq xatosi — keshdagini beramiz
                    self.last_error = str(e)[:200]
                    log.warning("GitHub release olinmadi: %s", e)
            return self.current

    async def _refresh(self) -> None:
        repo = self.settings.github_repo
        async with self._client() as client:
            r = await client.get(f"{API}/repos/{repo}/releases/latest")
            if r.status_code == 404:
                raise RuntimeError("release topilmadi (yoki token bu repo uchun emas)")
            if r.status_code in (401, 403):
                raise RuntimeError(f"GITHUB_TOKEN rad etildi ({r.status_code})")
            r.raise_for_status()
            rel = r.json()
            tag = str(rel.get("tag_name") or "latest")
            if self.current and self.current.tag == tag and self.current.path.exists():
                return
            asset = next((a for a in rel.get("assets") or [] if a.get("name") == ASSET_NAME), None)
            if not asset:
                raise RuntimeError(f"{tag} release ichida {ASSET_NAME} yo'q")
            if int(asset.get("size") or 0) > MAX_EXE_BYTES:
                raise RuntimeError("asset juda katta")
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            safe_tag = "".join(c for c in tag if c.isalnum() or c in ".-_")[:40] or "latest"
            target = self.cache_dir / f"SinfNazorat-{safe_tag}.exe"
            tmp = target.with_suffix(".part")
            size = 0
            async with client.stream("GET", f"{API}/repos/{repo}/releases/assets/{asset['id']}",
                                     headers={"Accept": "application/octet-stream"}) as resp:
                resp.raise_for_status()
                with open(tmp, "wb") as f:
                    async for chunk in resp.aiter_bytes(1 << 16):
                        size += len(chunk)
                        if size > MAX_EXE_BYTES:
                            raise RuntimeError("asset juda katta")
                        f.write(chunk)
            if size < 1024:
                tmp.unlink(missing_ok=True)
                raise RuntimeError("asset bo'sh")
            os.replace(tmp, target)
            for old in self.cache_dir.glob("SinfNazorat-*.exe"):
                if old != target:
                    old.unlink(missing_ok=True)
            self.current = CachedExe(target, safe_tag, size)
            log.info("agent %s keshlandi (%d KB)", safe_tag, size // 1024)


def safe_error(text: str) -> str | None:
    """Ochiq endpoint uchun: URL va repo nomisiz qisqa xato matni."""
    if not text:
        return None
    return re.sub(r"https?://\S+", "<url>", text)[:160]


# ---------------------------------------------------------------- havola, QR, taklif matni

def download_url(settings: Settings, code: str | None = None) -> str:
    """code berilsa — sinfga xos havola: fayl `SinfNazorat-<KOD>.exe` nomi bilan yuklanadi, agent o'z fayl
    nomidan kodni o'qiydi va noutbukni shu sinfga avtomatik ulaydi."""
    base = settings.public_url.rstrip("/")
    return f"{base}/d/{code}" if code else base + "/download"


def qr_png(url: str, scale: int = 8) -> bytes:
    import segno
    buf = io.BytesIO()
    segno.make(url, error="m").save(buf, kind="png", scale=scale, border=2)
    return buf.getvalue()


def invite_text(settings: Settings, code: str | None = None, class_name: str | None = None) -> str:
    """Ustoz sinf guruhiga forward qiladigan matn (Telegram caption ≤1024 belgi)."""
    url = download_url(settings, code)
    head = (f"💻 Sinf nazorat dasturini o'rnatish — {class_name}\n\n" if class_name
            else "💻 Sinf nazorat dasturini o'rnatish (IT darsi uchun)\n\n")
    if code:
        step3 = ("3️⃣ Ism-familiyangizni yozing va «Ro'yxatdan o'tish» ni bosing — noutbuk darhol sinfga "
                 f"qo'shiladi. Kod so'ralsa: {code}\n\n")
    else:
        step3 = ("3️⃣ Ism-familiyangizni yozing va «Ro'yxatdan o'tish» ni bosing. "
                 "Ustoz tasdiqlagach dastur tayyor — boshqa hech narsa qilish shart emas.\n\n")
    return (
        head
        + f"1️⃣ Notebookda shu havolani oching va faylni yuklab oling:\n{url}\n\n"
        "2️⃣ Yuklangan SinfNazorat faylini ishga tushiring. «Windows protected your PC» chiqsa: "
        "«More info» → «Run anyway» ni bosing.\n\n"
        + step3
        + "ℹ️ Dastur faqat dars vaqtida ishlaydi va o'sha paytda ekran burchagida "
        "🔴 «Dars nazorati yoqilgan» belgisi turadi."
    )
