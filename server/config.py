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

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> "Settings":
        env = dict(os.environ if env is None else env)
        public_url = env.get("PUBLIC_URL", "").strip().rstrip("/")
        host = (urlparse(public_url).hostname or "") if public_url else ""
        production = any(k.startswith("RAILWAY_ENVIRONMENT") for k in env) or host not in LOCAL_HOSTS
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
            dev_teacher_bypass=env.get("DEV_TEACHER_BYPASS", "0").strip().lower() in ("1", "true", "yes"),
            is_production=production,
        )
