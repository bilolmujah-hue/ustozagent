"""Darsni tanlangan o'quvchilar / guruh bilan boshlash. Darsga kirmaganlar to'liq jim qoladi."""
from fastapi.testclient import TestClient

from server import commands as cmd
from server.auth import Teacher, hash_token
from shared import protocol as P

from .conftest import FakePeer

T = Teacher(111, "Ustoz", via="browser")


def frame(kind=P.KIND_THUMB) -> bytes:
    return P.pack_frame(kind, 0, 320, 180, b"\xff\xd8" + b"x" * 50)


async def setup(hub, n=4):
    ids, peers, sessions = [], [], []
    for i in range(n):
        did = await hub.enroll(f"O'quvchi {i}", hash_token(f"t{i}"), "windows")
        p = FakePeer()
        sessions.append(hub.agent_connected(did, p))
        ids.append(did)
        peers.append(p)
    tp = FakePeer()
    ts = hub.teacher_connected(tp, T)
    return ids, peers, sessions, tp, ts


def silent(peer: FakePeer) -> bool:
    """Darsdan tashqari agent: welcome dan keyin hech qanday dars/lock/rejim/ulashish xabari yo'q."""
    return all(m["type"] == "welcome" for m in peer.json) and peer.shares == []


async def test_start_with_selected_members_others_silent(hub, notifier):
    ids, peers, sessions, tp, ts = await setup(hub)
    await hub.teacher_command(ts, {"type": "lesson_start", "members": [ids[0], ids[2]]})
    assert hub.members == {ids[0], ids[2]}
    assert peers[0].last("lesson")["active"] and peers[2].last("lesson")["active"]
    assert silent(peers[1]) and silent(peers[3])
    assert sessions[0].mode == P.MODE_THUMB and sessions[1].mode == P.MODE_IDLE
    st = tp.last("state")
    assert st["lesson"]["members"] == 2
    assert {d["id"]: d["in_lesson"] for d in st["devices"]} == {ids[0]: True, ids[1]: False, ids[2]: True, ids[3]: False}
    # darsda bo'lmagandan kadr va alert qabul qilinmaydi
    assert hub.agent_frame(sessions[1], frame()) == "not_member"
    assert hub.agent_frame(sessions[0], frame()) == "ok"
    await hub.agent_text(sessions[1], {"type": "alert", "kind": "blocked", "match": "youtube"})
    await hub.alerts.drain()
    assert notifier.alerts == [] and ids[1] not in hub.last_alert
    # bloklash, hammasini bloklash, ulashish — faqat a'zolarga
    await hub.teacher_command(ts, {"type": "lock", "device_ids": [ids[1]]})
    assert tp.last("error")["message"] == "O'quvchi darsda emas" and hub.locked == set()
    await hub.teacher_command(ts, {"type": "lock_all", "confirm": True})
    assert hub.locked == {ids[0], ids[2]}
    await hub.teacher_command(ts, {"type": "share_start", "targets": "all"})
    hub.teacher_frame(ts, P.pack_frame(P.KIND_SHARE, 0, 1600, 900, b"\xff\xd8s"))
    assert len(peers[0].shares) == 1 and len(peers[2].shares) == 1
    assert silent(peers[1]) and silent(peers[3])
    # dars tugadi — darsda bo'lmaganlarga baribir hech narsa yuborilmaydi
    await hub.stop_lesson()
    assert silent(peers[1]) and silent(peers[3])
    assert peers[0].last("lesson")["active"] is False and hub.members == set()


async def test_add_and_remove_during_lesson(hub, clock, notifier):
    ids, peers, sessions, tp, ts = await setup(hub, 3)
    await hub.teacher_command(ts, {"type": "lesson_start", "members": [ids[0]]})
    await hub.teacher_command(ts, {"type": "share_start", "targets": "all"})
    hub.teacher_frame(ts, P.pack_frame(P.KIND_SHARE, 0, 1600, 900, b"\xff\xd8s"))
    # qo'shish: dars xabari + ulashish oynasi + oxirgi kadr darhol
    await hub.teacher_command(ts, {"type": "lesson_add", "device_ids": [ids[1]]})
    assert ids[1] in hub.members and peers[1].last("lesson")["active"]
    assert peers[1].last("share")["active"] and len(peers[1].shares) == 1
    assert tp.last("done")["message"] == "1 ta o'quvchi darsga qo'shildi"
    await hub.teacher_command(ts, {"type": "lesson_add", "device_ids": [ids[1]]})
    assert tp.last("error")["message"] == "Tanlanganlar allaqachon darsda"
    # chiqarish: bloklangan bo'lsa ham ochiladi, jim bo'ladi, kadri tozalanadi
    hub.set_locked(ids[1], True)
    hub.agent_frame(sessions[1], frame())
    assert ids[1] in hub.thumbs
    await hub.teacher_command(ts, {"type": "view", "device_id": ids[1]})
    await hub.teacher_command(ts, {"type": "lesson_remove", "device_ids": [ids[1]]})
    assert ids[1] not in hub.members and ids[1] not in hub.locked and ids[1] not in hub.thumbs
    assert peers[1].last("lesson")["active"] is False and sessions[1].mode == P.MODE_IDLE
    assert ts.viewing is None
    assert tp.last("frames_clear")["device_ids"] == [ids[1]]
    assert hub.agent_frame(sessions[1], frame()) == "not_member"
    # chiqarilgan o'quvchi offline bo'lsa — alert yo'q
    hub.agent_disconnected(sessions[1])
    for _ in range(4):
        clock.advance(15)
        await hub.agent_text(sessions[0], {"type": "hb"})
        await hub.tick()
    await hub.alerts.drain()
    assert notifier.alerts == []
    # ro'yxatsiz — hech narsa
    await hub.teacher_command(ts, {"type": "lesson_remove"})
    assert tp.last("error")["message"] == "Hech kim tanlanmagan" and ids[0] in hub.members


async def test_remove_last_selected_share_target_stops_share(hub):
    ids, peers, sessions, tp, ts = await setup(hub, 2)
    await hub.teacher_command(ts, {"type": "lesson_start", "members": "all"})
    await hub.teacher_command(ts, {"type": "share_start", "targets": [ids[1]]})
    await hub.teacher_command(ts, {"type": "lesson_remove", "device_ids": [ids[1]]})
    assert hub.share is None


async def test_lesson_start_variants_and_errors(hub):
    ids, peers, sessions, tp, ts = await setup(hub, 2)
    await hub.teacher_command(ts, {"type": "lesson_start", "members": []})
    assert tp.last("error")["message"] == "Hech kim tanlanmagan" and not hub.lesson_active
    await hub.teacher_command(ts, {"type": "lesson_start", "members": [999]})
    assert tp.last("error")["message"] == "Hech kim tanlanmagan" and not hub.lesson_active
    await hub.teacher_command(ts, {"type": "lesson_start", "group_id": 42})
    assert tp.last("error")["message"] == "Sinf topilmadi"
    await hub.teacher_command(ts, {"type": "lesson_start"})  # eski panel: hammasi
    assert hub.members == set(ids) and hub.lesson_all
    # "hammasi" bilan boshlangan darsga yangi qabul qilingan qurilma ham kiradi
    late = await hub.enroll("Kech", hash_token("late"), "windows")
    assert late in hub.members


async def test_groups_and_group_lesson(hub):
    ids, peers, sessions, tp, ts = await setup(hub, 4)
    g7a, err = await hub.create_group("  7-A ")
    assert err is None and g7a["name"] == "7-A"
    assert (await hub.create_group("7-a"))[1] == "Bunday sinf bor"
    assert (await hub.create_group("   "))[1] == "Sinf nomi bo'sh"
    g7b, _ = await hub.create_group("7-B")
    assert await hub.set_group([ids[0], ids[1]], g7a["id"]) == (2, None)
    assert await hub.set_group([ids[2]], g7b["id"]) == (1, None)
    assert await hub.set_group([ids[3]], 999) == (0, "Sinf topilmadi")
    assert await hub.set_group([], g7a["id"]) == (0, "Hech kim tanlanmagan")
    st = tp.last("state")
    # "Default" — doim birinchi (qolgan o'quvchilar shu yerda)
    assert [(g["name"], g["count"]) for g in st["groups"]] == [("Default", 1), ("7-A", 2), ("7-B", 1)]
    assert {d["id"]: d["group_id"] for d in st["devices"]}[ids[0]] == g7a["id"]
    # guruh bilan dars: faqat guruh a'zolari, sarlavha — guruh nomi
    await hub.teacher_command(ts, {"type": "lesson_start", "group_id": g7a["id"]})
    assert hub.members == {ids[0], ids[1]} and hub.lesson_title == "7-A" and not hub.lesson_all
    assert tp.last("state")["lesson"]["title"] == "7-A"
    assert silent(peers[2]) and silent(peers[3])
    late = await hub.enroll("Kech", hash_token("late"), "windows")
    assert late not in hub.members  # tanlab boshlangan darsga avtomatik qo'shilmaydi
    await hub.stop_lesson()
    # nomini o'zgartirish / o'chirish
    assert await hub.rename_group(g7b["id"], "7-A") == "Bunday sinf bor"
    assert await hub.rename_group(g7b["id"], "8-B") is None and hub.groups[g7b["id"]] == "8-B"
    assert await hub.delete_group(g7a["id"])
    # o'chirilgan sinf o'quvchilari "Default" ga o'tadi (hech kim yo'qolmaydi); "Default" o'chmaydi
    assert hub.devices[ids[0]].group_id == hub.default_class and not await hub.delete_group(g7a["id"])
    assert not await hub.delete_group(hub.default_class)


async def test_members_survive_restart(hub, clock, notifier):
    from server.hub import Hub
    ids, peers, sessions, tp, ts = await setup(hub, 3)
    g, _ = await hub.create_group("9-V")
    await hub.set_group([ids[2]], g["id"])
    await hub.teacher_command(ts, {"type": "lesson_start", "members": [ids[0], ids[2]]})
    hub.set_locked(ids[2], True)
    await hub.alerts.drain()
    h2 = Hub(hub.db, hub.settings, notifier, clock=clock)
    await h2.load()
    assert h2.members == {ids[0], ids[2]} and h2.locked == {ids[2]} and not h2.lesson_all
    assert h2.devices[ids[2]].group_id == g["id"] and h2.groups == {hub.default_class: "Default", g["id"]: "9-V"}
    p = FakePeer()
    h2.agent_connected(ids[1], p)
    assert p.last("welcome")["lesson"]["active"] is False and p.last("welcome")["locked"] is False


async def test_bot_group_lesson_and_status(hub):
    ids, peers, sessions, tp, ts = await setup(hub, 3)
    g, _ = await hub.create_group("7-A")
    assert "topilmadi" in await cmd.start_lesson_command(hub, "Ustoz", "10-Z")
    assert "o'quvchi yo'q" in await cmd.start_lesson_command(hub, "Ustoz", "7-a")
    await hub.set_group([ids[1]], g["id"])
    text = await cmd.start_lesson_command(hub, "Ustoz", "7-a")
    assert "7-A: 1 o'quvchi" in text and hub.members == {ids[1]}
    status = cmd.status_text(hub)
    assert "7-A" in status and "O'quvchi 0 — darsda emas" in status and "O'quvchi 1 —" not in status
    assert "darsda emas" in cmd.lock_command(hub, "O'quvchi 0", True).text
    r = cmd.lock_command(hub, "", True)
    assert [b[0][1] for b in r.buttons] == [f"lock:{ids[1]}"]
    assert cmd.lock_all_prompt(hub, True).text == "1 ta notebook bloklansinmi?"


def test_groups_rest(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_PATH", str(tmp_path / "g.db"))
    monkeypatch.setenv("DEV_TEACHER_BYPASS", "1")
    monkeypatch.setenv("BOT_TOKEN", "")
    monkeypatch.setenv("PUBLIC_URL", "")
    monkeypatch.setenv("ENROLL_CODE", "rest-kod-123")
    from server.main import create_app
    with TestClient(create_app(), client=("127.0.0.1", 5000)) as c:
        d = c.post("/api/enroll", json={"name": "Ali", "code": "rest-kod-123"}).json()
        g = c.post("/api/groups", json={"name": "7-A"}).json()
        assert c.post("/api/groups", json={"name": "7-a"}).status_code == 409
        assert c.put("/api/device-group", json={"device_ids": [d["device_id"]], "group_id": g["id"]}).json()["count"] == 1
        got = {x["name"]: x["count"] for x in c.get("/api/groups").json()}
        assert got == {"Default": 0, "7-A": 1} and len(g["code"]) == 8
        assert c.patch(f"/api/groups/{g['id']}", json={"name": "7-B"}).status_code == 200
        assert c.put("/api/device-group", json={"device_ids": [], "group_id": None}).status_code == 422
        assert c.delete(f"/api/groups/{g['id']}").status_code == 200
        assert c.delete(f"/api/groups/{g['id']}").status_code == 404
