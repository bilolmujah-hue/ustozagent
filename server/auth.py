"""Autentifikatsiya: Telegram initData HMAC, agent tokenlari, IP ban."""
from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import secrets
import time
from collections import deque
from dataclasses import dataclass
from typing import Callable, Container
from urllib.parse import parse_qsl

from .config import Settings

INIT_DATA_MAX_AGE = 24 * 3600
DEV_TEACHER_ID = 0  # DEV bypass orqali kirgan "ustoz"


# ---------------- Telegram WebApp initData ----------------

ROLE_ADMIN, ROLE_TEACHER = "admin", "teacher"


@dataclass
class Teacher:
    id: int
    name: str
    via: str = "telegram"        # telegram | browser | dev
    sid_hash: str | None = None  # brauzer sessiyasi (chiqishda shu sessiyaning ulanishlari yopiladi)
    role: str | None = None      # admin | teacher — server har so'rovda qayta hisoblaydi (Hub.role_of)

    @property
    def is_admin(self) -> bool:
        return self.role == ROLE_ADMIN


class AllowedIds:
    """`in` operatori: bosh adminlar (env TEACHER_IDS) + bazadagi faol ustozlar (dinamik, bloklansa darhol chiqadi)."""

    def __init__(self, role_of: Callable[[int], str | None]):
        self.role_of = role_of

    def __contains__(self, uid) -> bool:
        return isinstance(uid, int) and self.role_of(uid) is not None


def verify_init_data(init_data: str, bot_token: str, teacher_ids: Container[int],
                     now: float | None = None, max_age: int = INIT_DATA_MAX_AGE) -> Teacher | None:
    """Telegram hujjatidagi algoritm:
    secret = HMAC_SHA256(key="WebAppData", msg=bot_token)
    hash   = hex(HMAC_SHA256(key=secret, msg=data_check_string))
    data_check_string = 'hash' dan boshqa barcha maydonlar, alifbo tartibida, "k=v", '\\n' bilan.
    """
    if not init_data or not bot_token:
        return None
    try:
        pairs = parse_qsl(init_data, keep_blank_values=True, strict_parsing=True)
    except ValueError:
        return None
    data = dict(pairs)
    if len(data) != len(pairs):  # takroriy kalitlar — shubhali
        return None
    received = data.pop("hash", None)
    if not received:
        return None
    check_string = "\n".join(f"{k}={v}" for k, v in sorted(data.items()))
    secret = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    expected = hmac.new(secret, check_string.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, received):
        return None
    try:
        auth_date = int(data.get("auth_date", "0"))
        user = json.loads(data.get("user", "{}"))
        user_id = int(user["id"])
    except (ValueError, KeyError, TypeError):
        return None
    now = time.time() if now is None else now
    if auth_date <= 0 or now - auth_date > max_age:
        return None
    if user_id not in teacher_ids:
        return None
    name = " ".join(x for x in (user.get("first_name"), user.get("last_name")) if x) or str(user_id)
    return Teacher(user_id, name)


def is_loopback(host: str | None) -> bool:
    try:
        return ipaddress.ip_address(host or "").is_loopback
    except ValueError:
        return False


def authenticate_teacher(init_data: str, client_host: str | None, settings: Settings) -> Teacher | None:
    teacher = verify_init_data(init_data, settings.bot_token, settings.teacher_ids)
    if teacher:
        return teacher
    # DEV: Telegramsiz lokal sinov (productionda majburan o'chiq)
    if settings.bypass_allowed and is_loopback(client_host):
        return Teacher(DEV_TEACHER_ID, "Dev ustoz", via="dev", role=ROLE_ADMIN)
    return None


# ---------------- Agent tokenlari ----------------

def new_token() -> str:
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def token_matches(token: str, token_hash: str) -> bool:
    return hmac.compare_digest(hash_token(token or ""), token_hash or "")


def code_matches(code: str, expected: str) -> bool:
    return bool(expected) and hmac.compare_digest((code or "").encode(), expected.encode())


# ---------------- IP ----------------

def client_ip(headers, client_host: str | None, trust_proxy: bool) -> str:
    """Railway proksi X-Forwarded-For ga haqiqiy IP ni oxiriga qo'shadi."""
    if trust_proxy:
        xff = headers.get("x-forwarded-for", "")
        if xff:
            return xff.split(",")[-1].strip()
    return client_host or "?"


class FailedAuthTracker:
    """Noto'g'ri auth ko'paysa IP vaqtincha bloklanadi.
    Sinf bitta NAT IP ortida bo'lishi mumkin, shuning uchun chegara yuqori."""

    def __init__(self, limit: int = 20, window: float = 300, ban_for: float = 600, clock=time.monotonic):
        self.limit, self.window, self.ban_for, self.clock = limit, window, ban_for, clock
        self.fails: dict[str, deque[float]] = {}
        self.banned: dict[str, float] = {}

    def is_banned(self, ip: str) -> bool:
        until = self.banned.get(ip)
        if until is None:
            return False
        if self.clock() >= until:
            del self.banned[ip]
            return False
        return True

    def fail(self, ip: str) -> None:
        now = self.clock()
        q = self.fails.setdefault(ip, deque())
        q.append(now)
        while q and now - q[0] > self.window:
            q.popleft()
        if len(q) >= self.limit:
            self.banned[ip] = now + self.ban_for
            q.clear()

    def cleanup(self) -> None:
        now = self.clock()
        for ip in [ip for ip, q in self.fails.items() if not q or now - q[-1] > self.window]:
            del self.fails[ip]
        for ip in [ip for ip, until in self.banned.items() if now >= until]:
            del self.banned[ip]


def _role_fn(app_state) -> Callable[[int], str | None]:
    hub = getattr(app_state, "hub", None)
    if hub is not None:
        return hub.role_of
    ids = app_state.settings.teacher_ids
    return lambda uid: ROLE_ADMIN if uid in ids else None


async def resolve_teacher(app_state, init_data: str, cookie: str | None, client_host: str | None,
                          origin: str | None, fetch_site: str | None, host: str | None) -> Teacher | None:
    """Telegram initData → brauzer sessiya cookie → DEV bypass (localhost). Rol (admin/teacher) shu yerda qo'yiladi."""
    settings: Settings = app_state.settings
    role_of = _role_fn(app_state)
    teacher = verify_init_data(init_data, settings.bot_token, AllowedIds(role_of))
    if teacher is None:
        web = getattr(app_state, "web_auth", None)
        if cookie and web is not None and web.request_ok(origin, fetch_site, host):
            teacher = await web.get_session(cookie)
    if teacher is not None:
        teacher.role = role_of(teacher.id)
        return teacher if teacher.role else None
    if settings.bypass_allowed and is_loopback(client_host):
        return Teacher(DEV_TEACHER_ID, "Dev ustoz", via="dev", role=ROLE_ADMIN)
    return None
