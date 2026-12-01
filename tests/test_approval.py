"""Ustoz tasdig'i: tasdiqlanmagan qurilma buyruq/kadr ololmaydi, rad etilgani ulanolmaydi."""
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from server.auth import Teacher, hash_token
from server.hub import MAX_PENDING, PENDING_TTL_S, Hub
from server.main import create_app
from shared import protocol as P

from .conftest import ENROLL_CODE, FakeNotifier, FakePeer, make_init_data, make_settings

TEACHER = Teacher(111, "Ustoz")


def frame() -> bytes:
    return P.pack_frame(P.KIND_THUMB, 0, 320, 180, b"\xff\xd8" + b"x" * 100)


async def pending_device(hub, name="Yangi O'quvchi") -> int:
    return await hub.enroll(name, hash_token("t-" + name), "windows", approved=False)


# ---------------------------------------------------------------- Hub

async def test_pending_device_gets_nothing(hub, notifier):
    did = await pending_device(hub)
    await hub.alerts.drain()
    assert notifier.enroll_requests == [(did, "Yangi O'quvchi")]
    assert did in hub.pending and did not in hub.devices
    tp = FakePeer()
    ts = hub.teacher_connected(tp, TEACHER)
    st = tp.last("state")
    assert [p["id"] for p in st["pending"]] == [did] and st["devices"] == []

    pa = FakePeer()
    s = hub.agent_connected(did, pa)
    w = pa.last("welcome")
    assert w["pending"] is True and w["lesson"]["active"] is False and "policy" not in w
    assert did not in hub.agents and did in hub.waiting

    await hub.start_lesson()
    assert hub.set_locked(did, True) == "Qurilma topilmadi"
    assert hub.set_locked_all(True) == (0, None)
    await hub.teacher_command(ts, {"type": "view", "device_id": did})
    await hub.set_policy({"mode": "blocklist", "blocklist": ["x"]})
    assert hub.agent_frame(s, frame()) == "pending" and tp.frames == []
    await hub.agent_text(s, {"type": "alert", "kind": "blocked", "match": "youtube"})
    await hub.agent_text(s, {"type": "hb"})
    await hub.alerts.drain()
    assert notifier.alerts == []
    # agentga faqat welcome va hb_ack bordi
    assert {m["type"] for m in pa.json} == {"welcome", "hb_ack"}


async def test_approve_moves_to_class(hub, notifier):
    did = await pending_device(hub)
    pa = FakePeer()
    s = hub.agent_connected(did, pa)
    await hub.start_lesson()
    tp = FakePeer()
    ts = hub.teacher_connected(tp, TEACHER)
    await hub.teacher_command(ts, {"type": "approve", "device_id": did})
    a = pa.last("approved")
    assert a and a["pending"] is False and a["lesson"]["active"] is True and a["mode"] == P.MODE_THUMB
    assert did in hub.devices and did in hub.agents and did not in hub.pending and s.approved
    assert hub.agent_frame(s, frame()) == "ok" and len(tp.frames) == 1
    assert hub.set_locked(did, True) is None and pa.last("lock")["locked"] is True
    assert tp.last("state")["pending"] == []
    assert "qabul qilindi" in tp.last("event")["item"]["text"]
    # ikkinchi marta — xato
    await hub.teacher_command(ts, {"type": "approve", "device_id": did})
    assert "topilmadi" in tp.last("error")["message"]


async def test_reject_closes_and_revokes(hub):
    did = await pending_device(hub)
    pa = FakePeer()
    hub.agent_connected(did, pa)
    assert await hub.reject_device(did) is None
    assert pa.closed and pa.close_code == P.CLOSE_REJECTED
    assert did not in hub.pending and did not in hub.waiting
    assert not await hub.authenticate_agent(did, "t-Yangi O'quvchi")


async def test_pending_survives_restart_and_expires(hub, clock, notifier):
    did = await pending_device(hub)
    await hub.alerts.drain()
    h2 = Hub(hub.db, hub.settings, notifier, clock=clock)
    await h2.load()
    assert did in h2.pending and did not in h2.devices
    clock.advance(PENDING_TTL_S + 1)
    p = FakePeer()
    h2.agent_connected(did, p)
    p.last_seen = clock()
    h2.waiting[did].last_seen = clock()
    await h2.tick()
    assert did not in h2.pending and p.close_code == P.CLOSE_REJECTED
    assert not await h2.authenticate_agent(did, "t-Yangi O'quvchi")


async def test_waiting_heartbeat_timeout(hub, clock):
    did = await pending_device(hub)
    p = FakePeer()
    hub.agent_connected(did, p)
    clock.advance(31)
    await hub.tick()
    assert p.closed and did not in hub.waiting and did in hub.pending


async def test_remove_device_rejects_pending(hub):
    did = await pending_device(hub)
    assert await hub.remove_device(did)
    assert did not in hub.pending


# ---------------------------------------------------------------- REST + WebSocket

@pytest.fixture
def client(tmp_path):
    app = create_app(make_settings(database_path=str(tmp_path / "a.db")), notifier=FakeNotifier(), start_bot=False)
    with TestClient(app) as c:
        yield c


def test_enroll_without_code_is_pending(client):
    r = client.post("/api/enroll", json={"name": "Vali"})
    assert r.status_code == 200 and r.json()["status"] == "pending"
    r2 = client.post("/api/enroll", json={"name": "Ali", "code": ENROLL_CODE})
    assert r2.json()["status"] == "approved"
    assert client.post("/api/enroll", json={"name": "Ali", "code": "xato"}).status_code == 403
    pending = client.app.state.hub.pending
    assert list(pending) == [r.json()["device_id"]]


def test_pending_ws_then_approve_then_reject_other(client):
    a = client.post("/api/enroll", json={"name": "Vali"}).json()
    b = client.post("/api/enroll", json={"name": "Hacker"}).json()
    teacher = {"X-Telegram-Init-Data": make_init_data()}
    with client.websocket_connect("/ws/agent") as ws:
        ws.send_json({"type": "hello", "device_id": a["device_id"], "token": a["token"]})
        assert ws.receive_json()["pending"] is True
        ws.send_bytes(frame())  # e'tiborsiz qoldiriladi
        r = client.post(f"/api/devices/{a['device_id']}/approve", headers=teacher)
        assert r.status_code == 200
        msg = ws.receive_json()
        assert msg["type"] == "approved" and msg["policy"]["mode"] == "blocklist"
    # rad etilgan qurilma ulanolmaydi
    assert client.delete(f"/api/devices/{b['device_id']}", headers=teacher).status_code == 200
    with client.websocket_connect("/ws/agent") as ws:
        ws.send_json({"type": "hello", "device_id": b["device_id"], "token": b["token"]})
        with pytest.raises(WebSocketDisconnect) as e:
            ws.receive_json()
        assert e.value.code == P.CLOSE_AUTH


def test_pending_cap(client, monkeypatch):
    import server.hub as H
    monkeypatch.setattr(H, "MAX_PENDING", 3)
    codes = [client.post("/api/enroll", json={"name": f"O'quvchi {i}"}).status_code for i in range(4)]
    assert codes == [200, 200, 200, 429]
    assert MAX_PENDING >= 22  # bitta sinf sig'adi


def test_enroll_requires_teacher_for_approve(client):
    a = client.post("/api/enroll", json={"name": "Vali"}).json()
    assert client.post(f"/api/devices/{a['device_id']}/approve").status_code == 401
