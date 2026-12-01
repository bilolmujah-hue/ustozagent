"""Integratsiya: REST + WebSocket haqiqiy FastAPI ilovasi orqali (TestClient)."""
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from server.main import create_app
from shared import protocol as P

from .conftest import ENROLL_CODE, FakeNotifier, make_init_data, make_settings


@pytest.fixture
def client(tmp_path):
    settings = make_settings(database_path=str(tmp_path / "t.db"))
    app = create_app(settings, notifier=FakeNotifier(), start_bot=False)
    with TestClient(app) as c:
        yield c


def enroll(client, name="Aliyev Vali"):
    r = client.post("/api/enroll", json={"code": ENROLL_CODE, "name": name})
    assert r.status_code == 200, r.text
    return r.json()


def test_health_and_panel(client):
    assert client.get("/health").json() == {"ok": True}
    assert client.get("/panel/").status_code == 200


def test_enroll_wrong_code(client):
    r = client.post("/api/enroll", json={"code": "xato", "name": "Vali"})
    assert r.status_code == 403


def test_enroll_ip_ban(client):
    for _ in range(20):
        client.post("/api/enroll", json={"code": "xato", "name": "Vali"})
    r = client.post("/api/enroll", json={"code": ENROLL_CODE, "name": "Vali"})
    assert r.status_code == 429


def test_ip_ban_does_not_disconnect_valid_class(client):
    """Bitta o'quvchi kodni 20 marta noto'g'ri tersa: enroll bloklanadi, lekin to'g'ri tokenli agentlar
    va haqiqiy ustoz ulanaveradi (sinf bitta NAT IP ortida)."""
    creds = enroll(client)
    for _ in range(20):
        client.post("/api/enroll", json={"code": "xato", "name": "Vali"})
    assert client.post("/api/enroll", json={"code": ENROLL_CODE, "name": "X"}).status_code == 429
    with client.websocket_connect("/ws/agent") as ws:
        ws.send_json({"type": "hello", "device_id": creds["device_id"], "token": creds["token"]})
        assert ws.receive_json()["type"] == "welcome"
    with client.websocket_connect("/ws/teacher") as ws:
        ws.send_json({"type": "auth", "init_data": make_init_data()})
        assert ws.receive_json()["type"] == "state"
    r = client.get("/api/policy", headers={"X-Telegram-Init-Data": make_init_data()})
    assert r.status_code == 200
    # ban paytida noto'g'ri token → 4429 (agent credentiallarini o'chirmasin), noto'g'ri initData → 429
    with client.websocket_connect("/ws/agent") as ws:
        ws.send_json({"type": "hello", "device_id": creds["device_id"], "token": "xato"})
        with pytest.raises(WebSocketDisconnect) as e:
            ws.receive_json()
        assert e.value.code == P.CLOSE_RATE
    assert client.get("/api/policy", headers={"X-Telegram-Init-Data": "x"}).status_code == 429


def test_agent_ws_bad_token(client):
    creds = enroll(client)
    with client.websocket_connect("/ws/agent") as ws:
        ws.send_json({"type": "hello", "device_id": creds["device_id"], "token": "xato"})
        with pytest.raises(WebSocketDisconnect) as e:
            ws.receive_json()
        assert e.value.code == P.CLOSE_AUTH


def test_teacher_ws_bad_init_data(client):
    with client.websocket_connect("/ws/teacher") as ws:
        ws.send_json({"type": "auth", "init_data": make_init_data(user_id=999)})
        assert ws.receive_json()["fatal"] is True


def test_full_flow(client):
    creds = enroll(client)
    did = creds["device_id"]
    assert creds["name"] == "Aliyev Vali" and len(creds["token"]) > 30
    with client.websocket_connect("/ws/agent") as agent:
        agent.send_json({"type": "hello", "device_id": did, "token": creds["token"], "platform": "windows"})
        welcome = agent.receive_json()
        assert welcome["type"] == "welcome" and welcome["lesson"]["active"] is False
        agent.send_json({"type": "hb"})
        assert agent.receive_json()["type"] == "hb_ack"

        with client.websocket_connect("/ws/teacher") as teacher:
            teacher.send_json({"type": "auth", "init_data": make_init_data()})
            state = teacher.receive_json()
            assert state["type"] == "state" and state["devices"][0]["online"] is True
            assert teacher.receive_json()["type"] == "events"

            teacher.send_json({"type": "lesson_start"})
            assert agent.receive_json() == {"type": "lesson", "active": True, "remaining_s": 5400}
            assert agent.receive_json() == {"type": "mode", "mode": "thumb"}

            jpeg = b"\xff\xd8" + b"j" * 500
            agent.send_bytes(P.pack_frame(P.KIND_THUMB, 0, 320, 180, jpeg))
            # ustoz: state, event, so'ng kadr
            got = None
            for _ in range(10):
                msg = teacher.receive()
                if msg.get("bytes"):
                    got = msg["bytes"]
                    break
            assert got and P.unpack_header(got).device_id == did and got.endswith(jpeg)

            teacher.send_json({"type": "lock", "device_id": did})
            assert agent.receive_json() == {"type": "lock", "locked": True}

            teacher.send_json({"type": "view", "device_id": did})
            assert agent.receive_json() == {"type": "mode", "mode": "big"}

            teacher.send_json({"type": "lesson_stop"})
            msgs = [agent.receive_json() for _ in range(3)]
            assert {"type": "lock", "locked": False} in msgs
            assert {"type": "mode", "mode": "idle"} in msgs


def test_teacher_rest(client):
    creds = enroll(client)
    h = {"X-Telegram-Init-Data": make_init_data()}
    assert client.get("/api/policy").status_code == 401
    pol = client.get("/api/policy", headers=h).json()
    assert "youtube" in pol["blocklist"] and pol["mode"] == "blocklist"
    r = client.put("/api/policy", headers=h, json={"mode": "whitelist", "blocklist": ["a"], "whitelist": ["code"]})
    assert r.json()["whitelist"] == ["code"]
    assert client.patch(f"/api/devices/{creds['device_id']}", headers=h, json={"name": "  Vali   A. "}).status_code == 200
    assert client.patch("/api/devices/999", headers=h, json={"name": "x"}).status_code == 404
    assert client.delete(f"/api/devices/{creds['device_id']}", headers=h).status_code == 200
    # revoke dan keyin token ishlamaydi
    with client.websocket_connect("/ws/agent") as ws:
        ws.send_json({"type": "hello", "device_id": creds["device_id"], "token": creds["token"]})
        with pytest.raises(WebSocketDisconnect) as e:
            ws.receive_json()
        assert e.value.code == P.CLOSE_AUTH
