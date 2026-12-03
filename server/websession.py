"""Panelni kompyuter brauzerida ochish: bir martalik kirish havolasi + HttpOnly cookie sessiya.

Oqim: botda /panel → "🖥 Kompyuterda ochish" (URL tugma) → GET /auth/login?t=... (token sarflanmaydi, faqat
tasdiq sahifasi — havola oldindan ko'rib chiquvchi botlar uni yeb qo'ymasin) → JS avtomatik POST /auth/login
→ token sarflanadi → sessiya cookie (HttpOnly, Secure, SameSite=Strict, 12 soat) → /panel/.

* Kirish tokeni: xotirada, 5 daqiqa, bir marta. Sessiyalar: SQLite da faqat sha256 xesh (server qayta ishga
  tushsa ham ustoz chiqib ketmaydi).
* Har foydalanishda ustoz hali ham ruxsatli ekani tekshiriladi (admin yoki bloklanmagan ustoz).
* Cookie bilan kirilganda Origin sarlavhasi bizning domen bo'lishi shart (CSRF / cross-site WebSocket).
"""
from __future__ import annotations

import hashlib
import secrets
import time
from dataclasses import dataclass
from urllib.parse import urlparse

from .auth import Teacher
from .config import Settings

COOKIE_NAME = "sn_session"
LOGIN_TTL_S = 5 * 60
SESSION_TTL_S = 12 * 3600
MAX_LOGINS_PER_TEACHER = 5


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


@dataclass
class _Login:
    teacher_id: int
    name: str
    expires: float


class WebAuth:
    def __init__(self, db, settings: Settings, clock=time.time, allowed=None):
        self.db, self.settings, self.clock = db, settings, clock
        self._logins: dict[str, _Login] = {}
        # allowed(uid) -> bool: bosh admin yoki faol ustoz (Hub o'rnatadi); standart — faqat TEACHER_IDS
        self.allowed = allowed or (lambda uid: uid in self.settings.teacher_ids)

    async def open(self) -> None:
        await self.db.conn.execute(
            "CREATE TABLE IF NOT EXISTS web_sessions (sid_hash TEXT PRIMARY KEY, teacher_id INTEGER NOT NULL,"
            " name TEXT NOT NULL, created_at REAL NOT NULL, expires_at REAL NOT NULL)")
        await self.db.conn.commit()
        await self.cleanup()

    # ------------------------------------------------------------ bir martalik kirish havolasi
    def issue_login(self, teacher_id: int, name: str) -> str:
        now = self.clock()
        self._drop_expired(now)
        mine = sorted((h for h, x in self._logins.items() if x.teacher_id == teacher_id),
                      key=lambda h: self._logins[h].expires)
        for h in mine[:max(0, len(mine) - MAX_LOGINS_PER_TEACHER + 1)]:
            del self._logins[h]  # eng eskilari
        token = secrets.token_urlsafe(32)
        self._logins[_hash(token)] = _Login(teacher_id, name, now + LOGIN_TTL_S)
        return token

    def login_url(self, token: str) -> str:
        return self.settings.public_url.rstrip("/") + "/auth/login?t=" + token

    def consume_login(self, token: str) -> Teacher | None:
        """Bir marta: muvaffaqiyatli yoki muddati o'tgan bo'lsa ham token o'chiriladi."""
        if not token or len(token) > 128:
            return None
        login = self._logins.pop(_hash(token), None)
        if login is None or self.clock() > login.expires:
            return None
        if not self.allowed(login.teacher_id):
            return None
        return Teacher(login.teacher_id, login.name, via="browser")

    def _drop_expired(self, now: float) -> None:
        for h in [h for h, x in self._logins.items() if now > x.expires]:
            del self._logins[h]

    # ------------------------------------------------------------ sessiyalar
    async def create_session(self, teacher: Teacher) -> str:
        sid = secrets.token_urlsafe(32)
        now = self.clock()
        await self.db.conn.execute(
            "INSERT INTO web_sessions(sid_hash, teacher_id, name, created_at, expires_at) VALUES (?,?,?,?,?)",
            (_hash(sid), teacher.id, teacher.name, now, now + SESSION_TTL_S))
        await self.db.conn.commit()
        return sid

    async def get_session(self, sid: str | None) -> Teacher | None:
        if not sid or len(sid) > 128:
            return None
        h = _hash(sid)
        async with self.db.conn.execute(
                "SELECT teacher_id, name, expires_at FROM web_sessions WHERE sid_hash=?", (h,)) as cur:
            row = await cur.fetchone()
        if not row or self.clock() > row["expires_at"] or not self.allowed(row["teacher_id"]):
            return None
        return Teacher(row["teacher_id"], row["name"], via="browser", sid_hash=h)

    async def delete_session(self, sid: str | None) -> str | None:
        if not sid or len(sid) > 128:
            return None
        h = _hash(sid)
        await self.db.conn.execute("DELETE FROM web_sessions WHERE sid_hash=?", (h,))
        await self.db.conn.commit()
        return h

    async def delete_teacher_sessions(self, teacher_id: int) -> int:
        cur = await self.db.conn.execute("DELETE FROM web_sessions WHERE teacher_id=?", (teacher_id,))
        await self.db.conn.commit()
        return cur.rowcount

    async def cleanup(self) -> None:
        self._drop_expired(self.clock())
        await self.db.conn.execute("DELETE FROM web_sessions WHERE expires_at < ?", (self.clock(),))
        await self.db.conn.commit()

    # ------------------------------------------------------------ cookie va Origin
    @property
    def secure_cookie(self) -> bool:
        return self.settings.public_url.startswith("https://") or self.settings.is_production

    def request_ok(self, origin: str | None, fetch_site: str | None, host: str | None) -> bool:
        """Cookie bilan kelgan so'rov boshqa saytdan emasligini tekshirish (CSRF, cross-site WebSocket).

        Brauzer WebSocket va POST/PUT/DELETE da doim Origin yuboradi; same-origin GET da esa Origin yo'q,
        lekin Sec-Fetch-Site bor. Ikkalasi ham yo'q bo'lsa — bu brauzer emas (CSRF xavfi yo'q)."""
        if origin:
            o = urlparse(origin)
            allowed = set()
            if self.settings.public_url:
                p = urlparse(self.settings.public_url)
                allowed.add(f"{p.scheme}://{p.netloc}".lower())
            if host and not self.settings.is_production:  # lokal sinov (127.0.0.1:port)
                allowed.update({f"http://{host}".lower(), f"https://{host}".lower()})
            return f"{o.scheme}://{o.netloc}".lower() in allowed
        if fetch_site:
            return fetch_site.lower() in ("same-origin", "none")
        return True
