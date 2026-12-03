"""Env o'zgaruvchilaridan sozlamalar."""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

log = logging.getLogger(__name__)

LOCAL_HOSTS = {"", "localhost", "127.0.0.1", "::1"}


def _int_list(raw: str) -> frozenset[int]:
    out = set()
    for part in raw.replace(";", ",").split(","):
        part = part.strip()
        if part:
            try:
                out.add(int(part))
            except ValueError:
                log.warning("TEACHER_IDS ichida noto'g'ri qiymat: %r", part)
    return frozenset(out)


@dataclass
class Settings:
    bot_token: str = ""
    teacher_ids: frozenset[int] = field(default_factory=frozenset)
    public_url: str = ""
    enroll_code: str = ""
    database_path: str = "data/sinf.db"
    lesson_max_minutes: int = 90
    tz_name: str = "Asia/Tashkent"
    log_level: str = "INFO"
    dev_teacher_bypass: bool = False
    is_production: bool = False
    bypass_requested_in_prod: bool = False         # DEV_TEACHER_BYPASS=1 productionda berilgan (majburan o'chirildi)
    github_token: str = ""                          # /download uchun (Releases dan .exe olish)
    github_repo: str = "bilolmujah-hue/ustozagent"

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.tz_name)

    @property
    def panel_url(self) -> str:
        return self.public_url.rstrip("/") + "/panel/"

    @property
    def bypass_allowed(self) -> bool:
        """DEV bypass faqat production bo'lmaganda ishlaydi (localhost tekshiruvi alohida)."""
        return self.dev_teacher_bypass and not self.is_production

    @property
    def trust_proxy(self) -> bool:
        """Railway ortida haqiqiy IP X-Forwarded-For da."""
        return self.is_production

    def problems(self, env: dict[str, str] | None = None) -> list[str]:
        """Productionda noto'g'ri/yetishmayotgan sozlamalar (logga ogohlantirish sifatida)."""
        env = dict(os.environ if env is None else env)
        out = []
        if not self.bot_token:
            out.append("BOT_TOKEN bo'sh — Telegram bot ishlamaydi")
        if not self.teacher_ids:
            out.append("TEACHER_IDS bo'sh — hech kim panelga kira olmaydi")
        if not self.public_url.startswith("https://"):
            out.append("PUBLIC_URL https:// bilan boshlanmaydi — Telegram Web App tugmasi chiqmaydi")
        if self.enroll_code and len(self.enroll_code) < 8:
            out.append("ENROLL_CODE juda qisqa (kamida 8 belgi) — yoki bo'sh qoldiring (ustoz tasdig'i rejimi)")
        if not self.github_token:
            out.append("GITHUB_TOKEN yo'q — /download (o'quvchilar uchun .exe havolasi) ishlamaydi")
        if self.bypass_requested_in_prod:
            out.append("DEV_TEACHER_BYPASS=1 productionda berilgan — MAJBURAN O'CHIRILDI. Railway Variables dan o'chiring")
        volume = env.get("RAILWAY_VOLUME_MOUNT_PATH", "").rstrip("/")
        if "RAILWAY_ENVIRONMENT" in env or "RAILWAY_ENVIRONMENT_NAME" in env:
            if not volume:
                out.append("Railway Volume ulanmagan — baza har deployda o'chib ketadi")
            elif not os.path.abspath(self.database_path).startswith(volume + "/")                     and not self.database_path.startswith(volume + "/"):
                out.append(f"DATABASE_PATH ({self.database_path}) Volume ({volume}) ichida emas")
        return out

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> "Settings":
        env = dict(os.environ if env is None else env)
        public_url = env.get("PUBLIC_URL", "").strip().rstrip("/")
        host = (urlparse(public_url).hostname or "") if public_url else ""
        production = any(k.startswith("RAILWAY_ENVIRONMENT") for k in env) or host not in LOCAL_HOSTS
        bypass = env.get("DEV_TEACHER_BYPASS", "0").strip().lower() in ("1", "true", "yes")
        try:
            max_min = int(env.get("LESSON_MAX_MINUTES", "90"))
        except ValueError:
            max_min = 90
        return cls(
            bot_token=env.get("BOT_TOKEN", "").strip(),
            teacher_ids=_int_list(env.get("TEACHER_IDS", "")),
            public_url=public_url,
            enroll_code=env.get("ENROLL_CODE", "").strip(),
            database_path=env.get("DATABASE_PATH", "data/sinf.db").strip() or "data/sinf.db",
            lesson_max_minutes=max(1, max_min),
            tz_name=env.get("TZ", "Asia/Tashkent").strip() or "Asia/Tashkent",
            log_level=env.get("LOG_LEVEL", "INFO").upper(),
            # Productionda bypass umuman yoqilmaydi (bypass_allowed ham, localhost tekshiruvi ham bor — 3 qavat himoya)
            dev_teacher_bypass=bypass and not production,
            is_production=production,
            bypass_requested_in_prod=bypass and production,
            github_token=env.get("GITHUB_TOKEN", "").strip(),
            github_repo=env.get("GITHUB_REPO", "").strip() or "bilolmujah-hue/ustozagent",
        )
