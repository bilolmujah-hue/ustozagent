"""1-bosqich (v2.0): rollar — bosh admin → ustozlar → sinflar → noutbuklar.

Asosiy talab: bir ustoz boshqa ustozning sinfi/noutbukini ko'ra ham, boshqara ham olmasin — bu SERVERDA tekshiriladi
(REST 404, WebSocket xato/jim, bot "topilmadi"). Migratsiya mavjud ma'lumotni yo'qotmaydi.
"""
import sqlite3

import pytest
from fastapi.testclient import TestClient

from server import commands as cmd
from server.auth import Teacher, hash_token
from server.config import Settings
from server.db import Database
from server.hub import ADMIN_ROOM, Hub
from server.main import create_app
from shared import protocol as P

from .conftest import BOT_TOKEN, TEACHER_ID, FakeNotifier, FakePeer, make_init_data, make_settings

ALI, VALI = 501, 502            # oddiy ustozlar (admin qo'shadi)
ADMIN = Teacher(TEACHER_ID, "Bosh admin")


def frame(kind=P.KIND_THUMB) -> bytes:
    return P.pack_frame(kind, 0, 320, 180, b"\xff\xd8" + b"x" * 50)


async def two_teachers(hub):
    """Ali: 7A (2 noutbuk), Vali: 9B (1 noutbuk). Hammasi ulangan."""
    assert await hub.add_staff(ALI, "Ali ustoz", TEACHER_ID) is None
    assert await hub.add_staff(VALI, "Vali ustoz", TEACHER_ID) is None
    a7, _ = await hub.create_group("7A", ALI)
    v9, _ = await hub.create_group("9B", VALI)
    d1 = await hub.enroll("Aziz", hash_token("1"), "windows", class_id=a7["id"])
    d2 = await hub.enroll("Bobur", hash_token("2"), "windows", class_id=a7["id"])
    d3 = await hub.enroll("Sardor", hash_token("3"), "windows", class_id=v9["id"])
    peers = {d: FakePeer() for d in (d1, d2, d3)}
    for d, p in peers.items():
        hub.agent_connected(d, p)
    return a7, v9, (d1, d2, d3), peers


# ------------------------------------------------------------------ migratsiya

async def test_migration_keeps_devices_and_groups(tmp_path):
    """v1.3 bazasi: guruhlar + guruhsiz qurilmalar → sinflar + "Default", hech narsa yo'qolmaydi."""
    path = tmp_path / "old.db"
    con = sqlite3.connect(path)
    con.executescript("""
        CREATE TABLE devices (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, token_hash TEXT NOT NULL,
            platform TEXT NOT NULL DEFAULT 'windows', created_at REAL NOT NULL, last_seen REAL,
            status TEXT NOT NULL DEFAULT 'approved', group_id INTEGER);
        CREATE TABLE groups (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL UNIQUE COLLATE NOCASE,
            created_at REAL NOT NULL);
        CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
        CREATE TABLE events (id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, device_id INTEGER,
            kind TEXT NOT NULL, text TEXT NOT NULL);
        INSERT INTO groups(id, name, created_at) VALUES (5, '7-A', 1);
        INSERT INTO devices(name, token_hash, created_at, group_id) VALUES ('Ali', 'h1', 1, 5), ('Vali', 'h2', 1, NULL);
        INSERT INTO devices(name, token_hash, created_at, status) VALUES ('Kutuvchi', 'h3', 1, 'pending');
        INSERT INTO events(ts, kind, text) VALUES (1, 'lesson', 'eski voqea');
    """)
    con.commit()
    con.close()
    for _ in range(2):  # ikkinchi ochilishda ham xato yo'q (idempotent)
        db = Database(str(path))
        await db.open()
        hub = Hub(db, make_settings(), FakeNotifier())
        await hub.load()
        names = {c.name: c for c in hub.classes.values()}
        assert set(names) == {"7-A", "Default"} and names["Default"].is_default
        assert names["7-A"].id == 5 and len(names["7-A"].code) == 8 and names["7-A"].owner is None
        by_name = {i.name: i for i in hub.devices.values()}
        assert by_name["Ali"].group_id == 5 and by_name["Vali"].group_id == hub.default_class
        assert [p.name for p in hub.pending.values()] == ["Kutuvchi"]
        assert [e["text"] for e in await db.recent_events(10)] == ["eski voqea"]  # admin lentasida qoladi
        await db.close()


async def test_old_live_lesson_restored_to_admin_room(hub, clock, notifier):
    d = await hub.enroll("Aziz", hash_token("1"), "windows")
    await hub.db.set_setting("live", {"lesson_started": clock(), "lesson_ends": clock() + 600,
                                      "locked": [d], "members": [d]})
    h2 = Hub(hub.db, hub.settings, notifier, clock=clock)
    await h2.load()
    assert h2.room(ADMIN_ROOM).lesson_active and h2.room(ADMIN_ROOM).locked == {d}


# ------------------------------------------------------------------ izolyatsiya (Hub / WebSocket)

async def test_teacher_sees_only_own_devices_and_frames(hub):
    a7, v9, (d1, d2, d3), peers = await two_teachers(hub)
    pa, pv, padm = FakePeer(), FakePeer(), FakePeer()
    ta = hub.teacher_connected(pa, Teacher(ALI, "Ali ustoz"))
    tv = hub.teacher_connected(pv, Teacher(VALI, "Vali ustoz"))
    hub.teacher_connected(padm, ADMIN)
    st_a, st_v = pa.last("state"), pv.last("state")
    assert {d["id"] for d in st_a["devices"]} == {d1, d2} and [g["name"] for g in st_a["groups"]] == ["7A"]
    assert {d["id"] for d in st_v["devices"]} == {d3} and [g["name"] for g in st_v["groups"]] == ["9B"]
    assert padm.last("state")["devices"] == [] and st_a["me"]["role"] == "teacher"
    assert padm.last("state")["me"]["role"] == "admin"
    # Ali darsi — faqat uning o'quvchilari; Valining o'quvchisi jim
    await hub.teacher_command(ta, {"type": "lesson_start", "members": "all"})
    assert peers[d1].last("lesson")["active"] and peers[d3].last("lesson") is None
    assert not pv.last("state")["lesson"]["active"]
    s1 = hub.agents[d1]
    assert hub.agent_frame(s1, frame()) == "ok"
    assert len(pa.frames) == 1 and pv.frames == [] and padm.frames == []
    assert hub.agent_frame(hub.agents[d3], frame()) == "no_lesson"
    # Ali Valining o'quvchisini bloklay / ko'ra / darsga qo'sha olmaydi
    await hub.teacher_command(ta, {"type": "lock", "device_ids": [d3]})
    assert pa.last("error")["message"] == "Qurilma topilmadi" and peers[d3].last("lock") is None
    await hub.teacher_command(ta, {"type": "lesson_add", "device_ids": [d3]})
    assert d3 not in hub.room(ALI).members
    await hub.teacher_command(ta, {"type": "view", "device_id": d3})
    assert ta.viewing is None
    await hub.teacher_command(ta, {"type": "share_start", "targets": [d3]})
    assert peers[d3].last("share") is None
    # Ali ruxsatsiz qabul qila olmaydi
    await hub.teacher_command(ta, {"type": "approve", "device_id": 999})
    assert "bosh admin" in pa.last("error")["message"]
    # bir vaqtda ikkala ustozning darsi — mustaqil
    await hub.teacher_command(tv, {"type": "lesson_start", "members": "all"})
    await hub.teacher_command(tv, {"type": "lock", "device_ids": [d3]})
    assert peers[d3].last("lock")["locked"] and hub.room(ALI).locked == set()
    await hub.teacher_command(ta, {"type": "lesson_stop"})
    assert hub.room(VALI).lesson_active and peers[d3].last("lesson")["active"]
    assert peers[d3].last("lock")["locked"] is True  # Ali darsi tugashi Valining o'quvchisini ochmaydi


async def test_events_and_alerts_go_only_to_owner(hub, notifier):
    a7, v9, (d1, d2, d3), peers = await two_teachers(hub)
    pa, pv = FakePeer(), FakePeer()
    ta = hub.teacher_connected(pa, Teacher(ALI, "Ali ustoz"))
    hub.teacher_connected(pv, Teacher(VALI, "Vali ustoz"))
    await hub.teacher_command(ta, {"type": "lesson_start", "members": "all"})
    await hub.agent_text(hub.agents[d1], {"type": "alert", "kind": "blocked", "match": "youtube", "title": "YouTube"})
    await hub.alerts.drain()
    assert [m["item"]["kind"] for m in pa.of_type("event")].count("alert") == 1
    assert pv.of_type("event") == []
    assert ("⚠️ Aziz: YouTube ochdi" in notifier.sent_to[-1][0]) and notifier.sent_to[-1][1] == [ALI]
    assert "alert" not in [e["kind"] for e in await hub.db.recent_events(50, room=VALI)]
    assert "alert" in [e["kind"] for e in await hub.db.recent_events(50, room=ALI)]


async def test_policy_per_teacher(hub):
    a7, v9, (d1, d2, d3), peers = await two_teachers(hub)
    await hub.set_policy({"mode": "whitelist", "whitelist": ["word"]}, ALI)
    assert peers[d1].last("policy")["mode"] == "whitelist" and peers[d3].last("policy") is None
    assert hub.room(VALI).policy["mode"] == "blocklist"


async def test_move_device_between_teachers_leaves_lesson(hub):
    a7, v9, (d1, d2, d3), peers = await two_teachers(hub)
    pa = FakePeer()
    ta = hub.teacher_connected(pa, Teacher(ALI, "Ali ustoz"))
    await hub.teacher_command(ta, {"type": "lesson_start", "members": "all"})
    hub.set_locked(d1, True)
    assert await hub.set_group([d1], v9["id"]) == (1, None)  # bosh admin ko'chirdi
    assert d1 not in hub.room(ALI).members and d1 not in hub.room(ALI).locked
    assert peers[d1].last("lesson")["active"] is False  # o'quvchi qotib qolmaydi
    assert hub.device_room_key(d1) == VALI


async def test_class_owner_and_delete_class(hub):
    a7, v9, (d1, d2, d3), peers = await two_teachers(hub)
    assert await hub.set_class_owner(a7["id"], VALI) is None
    assert hub.device_room_key(d1) == VALI
    assert await hub.set_class_owner(a7["id"], 777) == "Ustoz topilmadi"
    assert await hub.set_class_owner(hub.default_class, ALI) is not None
    assert await hub.delete_group(a7["id"])  # o'quvchilar "Default" ga (bosh admin)
    assert hub.devices[d1].group_id == hub.default_class and hub.device_room_key(d1) == ADMIN_ROOM


async def test_block_and_delete_teacher(hub):
    a7, v9, (d1, d2, d3), peers = await two_teachers(hub)
    pa = FakePeer()
    ta = hub.teacher_connected(pa, Teacher(ALI, "Ali ustoz"))
    await hub.teacher_command(ta, {"type": "lesson_start", "members": "all"})
    hub.set_locked(d1, True)
    assert await hub.update_staff(ALI, status="blocked") is None
    assert hub.role_of(ALI) is None and pa.closed and pa.last("error")["fatal"]
    assert not hub.room(ALI).lesson_active and peers[d1].last("lock")["locked"] is False  # hamma ochildi
    assert await hub.update_staff(ALI, status="active") is None and hub.role_of(ALI) == "teacher"
    assert await hub.delete_staff(ALI) and hub.role_of(ALI) is None
    assert hub.classes[a7["id"]].owner is None and hub.device_room_key(d1) == ADMIN_ROOM
    assert await hub.add_staff(TEACHER_ID, "X") == "Bu foydalanuvchi — bosh admin"
    assert await hub.add_staff(VALI, "X") == "Bu ustoz allaqachon qo'shilgan"
    assert await hub.add_staff(-5, "X") == "Telegram ID noto'g'ri"


async def test_bot_commands_scoped(hub):
    a7, v9, (d1, d2, d3), peers = await two_teachers(hub)
    text = await cmd.start_lesson_command(hub, "Ali", "", ALI)
    assert "2 o'quvchi" in text
    assert "topilmadi" in cmd.lock_command(hub, "Sardor", True, ALI).text   # Valining o'quvchisi
    assert cmd.lock_by_id(hub, d3, True, ALI) == "Dars boshlanmagan" or "topilmadi" in cmd.lock_by_id(hub, d3, True, ALI)
    assert peers[d3].last("lock") is None
    assert "bloklandi" in cmd.lock_command(hub, "Aziz", True, ALI).text
    st = cmd.status_text(hub, ALI)
    assert "Aziz" in st and "Sardor" not in st
    assert "topilmadi" in await cmd.start_lesson_command(hub, "Vali", "7A", VALI)


async def test_enroll_by_class_code(hub):
    await hub.add_staff(ALI, "Ali ustoz")
    a7, _ = await hub.create_group("7A", ALI)
    assert hub.class_by_code(a7["code"].lower()[:4] + "-" + a7["code"].lower()[4:]) == a7["id"]
    old = a7["code"]
    new = await hub.new_class_code(a7["id"])
    assert new != old and hub.class_by_code(old) is None and hub.class_by_code(new) == a7["id"]


# ------------------------------------------------------------------ REST

@pytest.fixture
def app_client(tmp_path):
    settings = make_settings(database_path=str(tmp_path / "r.db"))
    app = create_app(settings, notifier=FakeNotifier(), start_bot=False)
    with TestClient(app) as c:
        yield c


def H(uid: int) -> dict:
    return {"X-Telegram-Init-Data": make_init_data(uid)}


def test_rest_isolation_and_admin(app_client):
    c = app_client
    # oddiy ustoz hali qo'shilmagan → 401; admin endpointi — faqat admin
    assert c.get("/api/groups", headers=H(ALI)).status_code == 401
    assert c.post("/api/admin/teachers", json={"id": ALI, "name": "Ali ustoz"}, headers=H(TEACHER_ID)).status_code == 200
    assert c.post("/api/admin/teachers", json={"id": VALI, "name": "Vali ustoz"}, headers=H(TEACHER_ID)).status_code == 200
    assert c.get("/api/admin/overview", headers=H(ALI)).status_code == 403
    assert c.get("/api/me", headers=H(ALI)).json()["role"] == "teacher"
    a7 = c.post("/api/groups", json={"name": "7A"}, headers=H(ALI)).json()
    v9 = c.post("/api/groups", json={"name": "9B"}, headers=H(VALI)).json()
    assert c.post("/api/groups", json={"name": "7A"}, headers=H(VALI)).status_code == 200  # nom faqat ustoz ichida
    # sinf kodi bilan ro'yxatdan o'tish → darhol shu sinfga
    r = c.post("/api/enroll", json={"name": "Aziz", "code": a7["code"].lower()})
    assert r.status_code == 200 and r.json()["status"] == "approved" and r.json()["class"] == "7A"
    did = r.json()["device_id"]
    assert c.post("/api/enroll", json={"name": "X", "code": "ZZZZZZZZ"}).status_code == 403
    # Vali Alining sinfi/qurilmasiga tega olmaydi (404 — mavjudligi ham oshkor emas)
    assert [g["name"] for g in c.get("/api/groups", headers=H(VALI)).json()] == ["7A", "9B"]
    assert c.patch(f"/api/groups/{a7['id']}", json={"name": "X"}, headers=H(VALI)).status_code == 404
    assert c.delete(f"/api/groups/{a7['id']}", headers=H(VALI)).status_code == 404
    assert c.post(f"/api/groups/{a7['id']}/code", headers=H(VALI)).status_code == 404
    assert c.patch(f"/api/devices/{did}", json={"name": "X"}, headers=H(VALI)).status_code == 404
    assert c.delete(f"/api/devices/{did}", headers=H(VALI)).status_code == 404
    assert c.put("/api/device-group", json={"device_ids": [did], "group_id": v9["id"]}, headers=H(VALI)).status_code == 404
    assert c.put("/api/device-group", json={"device_ids": [did], "group_id": v9["id"]}, headers=H(ALI)).status_code == 404
    assert c.get(f"/api/invite?group_id={a7['id']}", headers=H(VALI)).status_code == 404
    assert c.post(f"/api/devices/{did}/approve", headers=H(ALI)).status_code == 403
    # Ali o'zinikini boshqaradi
    assert c.patch(f"/api/devices/{did}", json={"name": "Aziz K."}, headers=H(ALI)).status_code == 200
    inv = c.get(f"/api/invite?group_id={a7['id']}", headers=H(ALI)).json()
    assert inv["url"].endswith("/d/" + a7["code"]) and a7["code"] in inv["text"]
    # WebSocket: Vali Alining qurilmasini ko'rmaydi
    with c.websocket_connect("/ws/teacher") as ws:
        ws.send_json({"type": "auth", "init_data": make_init_data(VALI)})
        st = ws.receive_json()
        assert st["type"] == "state" and st["devices"] == [] and st["pending"] == []
    # admin hamma narsani ko'radi, ustozni bloklaydi
    ov = c.get("/api/admin/overview", headers=H(TEACHER_ID)).json()
    assert ov["stats"]["teachers"] == 2 and ov["stats"]["devices"] == 1
    assert {x["name"] for x in ov["classes"]} >= {"Default", "7A", "9B"}
    assert c.patch(f"/api/admin/teachers/{ALI}", json={"status": "blocked"}, headers=H(TEACHER_ID)).status_code == 200
    assert c.get("/api/groups", headers=H(ALI)).status_code == 401
    with c.websocket_connect("/ws/teacher") as ws:
        ws.send_json({"type": "auth", "init_data": make_init_data(ALI)})
        assert ws.receive_json()["fatal"] is True
    assert c.delete(f"/api/admin/teachers/{ALI}", headers=H(TEACHER_ID)).status_code == 200
    # Valida ham "7A" bor → 409; nomini o'zgartirgach biriktirish mumkin
    assert c.patch(f"/api/admin/classes/{a7['id']}", json={"teacher_id": VALI}, headers=H(TEACHER_ID)).status_code == 409
    assert c.patch(f"/api/groups/{a7['id']}", json={"name": "7A-eski"}, headers=H(TEACHER_ID)).status_code == 200
    assert c.patch(f"/api/admin/classes/{a7['id']}", json={"teacher_id": VALI}, headers=H(TEACHER_ID)).status_code == 200
    assert [d["id"] for d in c.get("/api/admin/overview", headers=H(TEACHER_ID)).json()["devices"]] == [did]
    assert "7A-eski" in [g["name"] for g in c.get("/api/groups", headers=H(VALI)).json()]


def test_class_download_link(app_client):
    c = app_client
    g = c.post("/api/groups", json={"name": "7A"}, headers=H(TEACHER_ID)).json()
    assert c.get("/d/NOTACODE").status_code == 404
    r = c.get(f"/d/{g['code']}")  # .exe hali keshlanmagan (GITHUB_TOKEN yo'q) → 503, lekin kod qabul qilindi
    assert r.status_code == 503
    assert c.get(f"/download/qr.png?c={g['code']}").headers["content-type"] == "image/png"


# ------------------------------------------------------------------ DEV_TEACHER_BYPASS

def test_dev_bypass_forced_off_in_production():
    s = Settings.from_env({"DEV_TEACHER_BYPASS": "1", "RAILWAY_ENVIRONMENT": "production",
                           "PUBLIC_URL": "http://localhost"})
    assert s.is_production and not s.dev_teacher_bypass and not s.bypass_allowed and s.bypass_requested_in_prod
    assert any("DEV_TEACHER_BYPASS" in p for p in s.problems({}))
    s2 = Settings.from_env({"DEV_TEACHER_BYPASS": "1", "PUBLIC_URL": "https://x.up.railway.app"})
    assert not s2.bypass_allowed
    local = Settings.from_env({"DEV_TEACHER_BYPASS": "1", "PUBLIC_URL": ""})
    assert local.bypass_allowed and not local.bypass_requested_in_prod


def test_dev_bypass_rejected_by_server_in_production(tmp_path):
    settings = Settings.from_env({"DEV_TEACHER_BYPASS": "1", "RAILWAY_ENVIRONMENT": "production",
                                  "BOT_TOKEN": BOT_TOKEN, "TEACHER_IDS": str(TEACHER_ID),
                                  "DATABASE_PATH": str(tmp_path / "p.db"), "PUBLIC_URL": "https://x.example"})
    app = create_app(settings, notifier=FakeNotifier(), start_bot=False)
    with TestClient(app, client=("127.0.0.1", 5000)) as c:  # hatto localhost'dan ham
        assert c.get("/api/groups").status_code == 401
        with c.websocket_connect("/ws/teacher") as ws:
            ws.send_json({"type": "auth", "init_data": ""})
            assert ws.receive_json()["fatal"] is True


# ------------------------------------------------------------------ agent: kod fayl nomidan

def test_join_code_from_filename():
    from agent.joincode import clean_code, code_from_filename
    assert code_from_filename(r"C:\Users\u\Downloads\SinfNazorat-AB3K9QRT.exe") == "AB3K9QRT"
    assert code_from_filename("SinfNazorat-ab3k9qrt (1).exe") == "AB3K9QRT"
    assert code_from_filename("SinfNazorat.exe") is None
    assert code_from_filename("SinfNazorat (2).exe") is None
    assert code_from_filename("Boshqa-AB3K9QRT.exe") is None
    assert clean_code(" ab3k9qrt ") == "AB3K9QRT" and clean_code("x;rm") is None
