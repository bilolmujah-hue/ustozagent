"""Panelni kompyuter brauzerida ochish: bir martalik havola, HttpOnly cookie sessiya, Origin tekshiruvi, chiqish."""
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from server.db import Database
from server.main import create_app
from server.websession import COOKIE_NAME, LOGIN_TTL_S, SESSION_TTL_S, WebAuth

from .conftest import TEACHER_ID, FakeClock, FakeNotifier, make_init_data, make_settings

ORIGIN = {"origin": "http://testserver"}


@pytest.fixture
async def web(clock):
    db = Database(":memory:")
    await db.open()
    w = WebAuth(db, make_settings(public_url="https://sinf.example"), clock=clock)
    await w.open()
    yield w
    await db.close()


async def test_login_token_single_use_and_expiry(web: WebAuth, clock: FakeClock):
    t = web.issue_login(TEACHER_ID, "Ustoz")
    assert web.login_url(t) == f"https://sinf.example/auth/login?t={t}"
    teacher = web.consume_login(t)
    assert teacher and teacher.id == TEACHER_ID and teacher.via == "browser"
    assert web.consume_login(t) is None  # bir marta
    t2 = web.issue_login(TEACHER_ID, "Ustoz")
    clock.advance(LOGIN_TTL_S + 1)
    assert web.consume_login(t2) is None  # 5 daqiqa
    assert web.consume_login("") is None and web.consume_login("x" * 500) is None


async def test_login_for_removed_teacher_and_limit(web: WebAuth):
    stranger = web.issue_login(999, "Begona")
    assert web.consume_login(stranger) is None  # TEACHER_IDS da yo'q
    tokens = [web.issue_login(TEACHER_ID, "U") for _ in range(8)]
    assert sum(web.consume_login(t) is not None for t in tokens) == 5  # eng yangi 5 tasi qoladi


async def test_session_lifecycle(web: WebAuth, clock: FakeClock):
    teacher = web.consume_login(web.issue_login(TEACHER_ID, "Ustoz"))
    sid = await web.create_session(teacher)
    got = await web.get_session(sid)
    assert got.id == TEACHER_ID and got.via == "browser" and got.sid_hash
    async with web.db.conn.execute("SELECT sid_hash FROM web_sessions") as cur:
        assert sid not in [r[0] for r in await cur.fetchall()]  # bazada faqat xesh
    clock.advance(SESSION_TTL_S + 1)
    assert await web.get_session(sid) is None  # 12 soat
    sid2 = await web.create_session(teacher)
    await web.delete_session(sid2)
    assert await web.get_session(sid2) is None
    web.settings.teacher_ids = frozenset()
    sid3 = await web.create_session(teacher)
    assert await web.get_session(sid3) is None  # ustoz ro'yxatdan olib tashlansa — sessiya ishlamaydi


def test_request_ok_rules():
    prod = WebAuth(None, make_settings(public_url="https://sinf.example", is_production=True))
    assert prod.request_ok("https://sinf.example", None, "sinf.example")
    assert not prod.request_ok("https://evil.example", None, "sinf.example")
    assert not prod.request_ok("http://sinf.example", None, "sinf.example")
    assert prod.request_ok(None, "same-origin", "sinf.example")
    assert not prod.request_ok(None, "cross-site", "sinf.example")
    assert prod.request_ok(None, None, "sinf.example")  # brauzer emas — CSRF xavfi yo'q
    assert prod.secure_cookie


@pytest.fixture
def client(tmp_path):
    app = create_app(make_settings(database_path=str(tmp_path / "w.db")), notifier=FakeNotifier(), start_bot=False)
    with TestClient(app) as c:
        yield c


def login(client) -> str:
    """Telegram ichidagi paneldan havola olib, brauzerda kirish (GET → POST)."""
    r = client.post("/api/browser-link", headers={"X-Telegram-Init-Data": make_init_data()})
    assert r.status_code == 200
    token = r.json()["url"].split("t=", 1)[1]
    page = client.get("/auth/login", params={"t": token})
    assert page.status_code == 200 and 'name="t"' in page.text
    assert page.headers["referrer-policy"] == "no-referrer" and page.headers["cache-control"] == "no-store"
    r = client.post("/auth/login", content=f"t={token}", follow_redirects=False,
                    headers={"content-type": "application/x-www-form-urlencoded"})
    assert r.status_code == 303 and r.headers["location"] == "/panel/"
    cookie = r.headers["set-cookie"]
    assert COOKIE_NAME in cookie and "HttpOnly" in cookie and "samesite=strict" in cookie.lower()
    assert "Max-Age=43200" in cookie
    # token bir martalik
    again = client.post("/auth/login", content=f"t={token}", headers={"content-type": "application/x-www-form-urlencoded"})
    assert again.status_code == 400 and "eskirgan" in again.text
    return r.cookies[COOKIE_NAME]


def test_browser_login_flow(client):
    assert client.post("/api/browser-link").status_code == 401  # faqat ustoz
    sid = login(client)
    client.cookies.clear()
    hdr = {"cookie": f"{COOKIE_NAME}={sid}"}
    me = client.get("/api/me", headers={**hdr, "sec-fetch-site": "same-origin"})
    assert me.json() == {"id": TEACHER_ID, "name": "Ustoz Aka", "via": "browser",
                         "role": "admin"}
    assert client.get("/api/policy", headers={**hdr, "sec-fetch-site": "cross-site"}).status_code == 401
    with client.websocket_connect("/ws/teacher", headers={**hdr, **ORIGIN}) as ws:
        ws.send_json({"type": "auth", "init_data": ""})
        state = ws.receive_json()
        assert state["type"] == "state" and state["me"]["via"] == "browser"
        # chiqish: shu sessiya ulanishi yopiladi, cookie endi ishlamaydi
        assert client.post("/auth/logout", headers={**hdr, "origin": "https://evil.example"}).status_code == 403
        r = client.post("/auth/logout", headers={**hdr, **ORIGIN})
        assert r.status_code == 200 and COOKIE_NAME in r.headers["set-cookie"]
        msgs = []
        with pytest.raises(WebSocketDisconnect):
            while True:
                msgs.append(ws.receive_json())
        assert any(m.get("reason") == "logout" for m in msgs)
    assert client.get("/api/me", headers=hdr).status_code == 401


def test_cross_site_websocket_rejected(client):
    sid = login(client)
    client.cookies.clear()
    with client.websocket_connect("/ws/teacher", headers={"cookie": f"{COOKIE_NAME}={sid}",
                                                          "origin": "https://evil.example"}) as ws:
        ws.send_json({"type": "auth", "init_data": ""})
        msg = ws.receive_json()
        assert msg["type"] == "error" and msg["fatal"]


def test_bad_login_links(client):
    assert client.get("/auth/login").status_code == 400
    assert client.get("/auth/login", params={"t": "<script>"}).status_code == 400
    r = client.post("/auth/login", content="t=nonexistent", headers={"content-type": "application/x-www-form-urlencoded"})
    assert r.status_code == 400 and "set-cookie" not in r.headers


def test_bot_panel_keyboard():
    from server.bot import _panel_kb
    https = make_settings(public_url="https://sinf.example")
    kb = _panel_kb(https, "https://sinf.example/auth/login?t=abc")
    assert kb.inline_keyboard[0][0].web_app.url == "https://sinf.example/panel/"
    assert kb.inline_keyboard[1][0].url.endswith("t=abc") and "Kompyuterda" in kb.inline_keyboard[1][0].text
    assert len(_panel_kb(https).inline_keyboard) == 1
    assert _panel_kb(make_settings(public_url="http://127.0.0.1:8000"), "x") is None
