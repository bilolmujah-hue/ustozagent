"""initData HMAC, agent token, enroll kodi, IP ban, dev bypass."""
import time

from server.auth import (
    FailedAuthTracker, authenticate_teacher, client_ip, code_matches, hash_token, new_token,
    token_matches, verify_init_data,
)
from server.config import Settings

from .conftest import BOT_TOKEN, TEACHER_ID, make_init_data, make_settings

TEACHERS = frozenset({TEACHER_ID})


def test_init_data_valid():
    t = verify_init_data(make_init_data(), BOT_TOKEN, TEACHERS)
    assert t and t.id == TEACHER_ID and t.name == "Ustoz Aka"


def test_init_data_tampered():
    data = make_init_data().replace("Ustoz", "Hacker")
    assert verify_init_data(data, BOT_TOKEN, TEACHERS) is None


def test_init_data_wrong_bot_token():
    assert verify_init_data(make_init_data(bot_token="999:other"), BOT_TOKEN, TEACHERS) is None


def test_init_data_expired():
    old = int(time.time()) - 25 * 3600
    assert verify_init_data(make_init_data(auth_date=old), BOT_TOKEN, TEACHERS) is None
    fresh = int(time.time()) - 23 * 3600
    assert verify_init_data(make_init_data(auth_date=fresh), BOT_TOKEN, TEACHERS) is not None


def test_init_data_foreign_user():
    assert verify_init_data(make_init_data(user_id=999), BOT_TOKEN, TEACHERS) is None


def test_init_data_garbage():
    for bad in ["", "hash=abc", "a=1&b=2", "%%%", "user=1&hash=" + "0" * 64]:
        assert verify_init_data(bad, BOT_TOKEN, TEACHERS) is None
    assert verify_init_data(make_init_data(), "", TEACHERS) is None


def test_token_hash_and_compare():
    tok = new_token()
    h = hash_token(tok)
    assert tok not in h and len(h) == 64
    assert token_matches(tok, h)
    assert not token_matches(tok + "x", h)
    assert not token_matches("", h)


def test_enroll_code_compare():
    assert code_matches("abc", "abc")
    assert not code_matches("abd", "abc")
    assert not code_matches("", "")  # bo'sh ENROLL_CODE — ro'yxatdan o'tish yopiq


def test_ip_ban():
    now = [0.0]
    tr = FailedAuthTracker(limit=3, window=60, ban_for=100, clock=lambda: now[0])
    for _ in range(2):
        tr.fail("1.2.3.4")
    assert not tr.is_banned("1.2.3.4")
    tr.fail("1.2.3.4")
    assert tr.is_banned("1.2.3.4")
    assert not tr.is_banned("5.6.7.8")
    now[0] = 101
    assert not tr.is_banned("1.2.3.4")


def test_client_ip_proxy():
    headers = {"x-forwarded-for": "6.6.6.6, 10.0.0.1"}
    assert client_ip(headers, "100.64.0.2", trust_proxy=True) == "10.0.0.1"
    assert client_ip(headers, "100.64.0.2", trust_proxy=False) == "100.64.0.2"


def test_dev_bypass_only_local_and_not_production():
    dev = make_settings(dev_teacher_bypass=True)
    assert authenticate_teacher("", "127.0.0.1", dev).id == 0
    assert authenticate_teacher("", "192.168.1.5", dev) is None
    prod = make_settings(dev_teacher_bypass=True, is_production=True)
    assert authenticate_teacher("", "127.0.0.1", prod) is None
    off = make_settings(dev_teacher_bypass=False)
    assert authenticate_teacher("", "127.0.0.1", off) is None


def test_settings_production_detection():
    s = Settings.from_env({"DEV_TEACHER_BYPASS": "1", "PUBLIC_URL": "https://x.up.railway.app"})
    assert s.is_production and not s.bypass_allowed
    s = Settings.from_env({"DEV_TEACHER_BYPASS": "1", "RAILWAY_ENVIRONMENT_NAME": "production"})
    assert s.is_production and not s.bypass_allowed
    s = Settings.from_env({"DEV_TEACHER_BYPASS": "1", "PUBLIC_URL": "http://127.0.0.1:8000"})
    assert not s.is_production and s.bypass_allowed
    s = Settings.from_env({"TEACHER_IDS": "1, 2,x,3", "LESSON_MAX_MINUTES": "abc"})
    assert s.teacher_ids == {1, 2, 3} and s.lesson_max_minutes == 90
