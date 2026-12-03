"""Umumiy fixture lar: soxta soat, soxta peer, soxta notifier, initData yasash."""
from __future__ import annotations

import hashlib
import hmac
import json
import time
from urllib.parse import urlencode

import pytest

from server.config import Settings
from server.db import Database
from server.hub import Hub

BOT_TOKEN = "123456:TEST-token"
TEACHER_ID = 111
ENROLL_CODE = "sinf-kodi-42"


def make_init_data(user_id: int = TEACHER_ID, auth_date: int | None = None, bot_token: str = BOT_TOKEN,
                   extra: dict | None = None) -> str:
    fields = {
        "query_id": "AAF1",
        "user": json.dumps({"id": user_id, "first_name": "Ustoz", "last_name": "Aka"}, separators=(",", ":")),
        "auth_date": str(int(time.time()) if auth_date is None else auth_date),
        "signature": "abc",
    }
    fields.update(extra or {})
    check = "\n".join(f"{k}={v}" for k, v in sorted(fields.items()))
    secret = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    fields["hash"] = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    return urlencode(fields)


class FakeClock:
    def __init__(self, t: float = 1_760_000_000.0):
        self.t = t

    def __call__(self) -> float:
        return self.t

    def advance(self, s: float) -> None:
        self.t += s


class FakePeer:
    def __init__(self):
        self.json: list[dict] = []
        self.frames: list[bytes] = []
        self.shares: list[bytes] = []
        self.closed = False
        self.close_code: int | None = None

    def send_json(self, msg: dict) -> None:
        if not self.closed:
            self.json.append(msg)

    def send_frame(self, data: bytes) -> bool:
        if self.closed:
            return False
        self.frames.append(data)
        return True

    def send_big(self, data: bytes) -> None:
        self.send_frame(data)

    def send_share(self, data: bytes) -> None:
        if not self.closed:
            self.shares.append(data)

    def close(self, code: int = 1000, reason: str = "") -> None:
        if not self.closed:
            self.closed, self.close_code = True, code

    def of_type(self, kind: str) -> list[dict]:
        return [m for m in self.json if m.get("type") == kind]

    def last(self, kind: str) -> dict | None:
        items = self.of_type(kind)
        return items[-1] if items else None


class FakeNotifier:
    def __init__(self):
        self.alerts: list[tuple[str, int | None]] = []
        self.infos: list[str] = []
        self.enroll_requests: list[tuple[int, str]] = []
        self.sent_to: list[tuple[str, list[int] | None]] = []   # (matn, qabul qiluvchilar)

    async def alert(self, text: str, device_id: int | None, to: list[int] | None = None) -> None:
        self.alerts.append((text, device_id))
        self.sent_to.append((text, to))

    async def info(self, text: str, to: list[int] | None = None) -> None:
        self.infos.append(text)
        self.sent_to.append((text, to))

    async def enroll_request(self, device_id: int, name: str, platform: str, hm: str) -> None:
        self.enroll_requests.append((device_id, name))


def make_settings(**kw) -> Settings:
    base = dict(bot_token=BOT_TOKEN, teacher_ids=frozenset({TEACHER_ID}), enroll_code=ENROLL_CODE,
                database_path=":memory:", lesson_max_minutes=90, public_url="")
    base.update(kw)
    return Settings(**base)


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def notifier() -> FakeNotifier:
    return FakeNotifier()


@pytest.fixture
async def hub(clock, notifier):
    db = Database(":memory:")
    await db.open()
    h = Hub(db, make_settings(), notifier, clock=clock)
    await h.load()
    yield h
    await h.alerts.drain()
    await db.close()
