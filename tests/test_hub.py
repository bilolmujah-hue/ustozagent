"""Hub mantig'i: rejimlar, lock, dars, kadrlar, offline, alertlar, rate limit."""
from server.auth import Teacher, hash_token
from shared import protocol as P

from .conftest import FakePeer

TEACHER = Teacher(111, "Ustoz")


def frame(kind=P.KIND_THUMB, size=100) -> bytes:
    return P.pack_frame(kind, 0, 320, 180, b"\xff\xd8" + b"x" * size)


async def add_device(hub, name="Aliyev Vali") -> int:
    return await hub.enroll(name, hash_token("t-" + name), "windows")


async def test_modes_idle_thumb_big(hub):
    a = await add_device(hub, "Aliyev Vali")
    b = await add_device(hub, "Karimova Zuhra")
    pa, pb = FakePeer(), FakePeer()
    sa = hub.agent_connected(a, pa)
    sb = hub.agent_connected(b, pb)
    assert pa.last("welcome")["mode"] == P.MODE_IDLE
    await hub.start_lesson()
    # dars bor, lekin panel yopiq → idle
    assert sa.mode == P.MODE_IDLE and sb.mode == P.MODE_IDLE
    tp = FakePeer()
    ts = hub.teacher_connected(tp, TEACHER)
    assert pa.last("mode")["mode"] == P.MODE_THUMB and pb.last("mode")["mode"] == P.MODE_THUMB
    await hub.teacher_command(ts, {"type": "view", "device_id": a})
    assert sa.mode == P.MODE_BIG and sb.mode == P.MODE_THUMB
    await hub.teacher_command(ts, {"type": "view", "device_id": None})
    assert sa.mode == P.MODE_THUMB
    hub.teacher_disconnected(ts)
    assert sa.mode == P.MODE_IDLE and sb.mode == P.MODE_IDLE


async def test_frame_rejected_outside_lesson(hub):
    a = await add_device(hub)
    s = hub.agent_connected(a, FakePeer())
    tp = FakePeer()
    hub.teacher_connected(tp, TEACHER)
    assert hub.agent_frame(s, frame()) == "no_lesson"
    assert tp.frames == [] and hub.thumbs == {}


async def test_frames_routed_and_cleared_on_stop(hub):
    a = await add_device(hub)
    pa = FakePeer()
    s = hub.agent_connected(a, pa)
    await hub.start_lesson()
    tp, tv = FakePeer(), FakePeer()
    hub.teacher_connected(tp, TEACHER)
    viewer = hub.teacher_connected(tv, TEACHER)
    assert hub.agent_frame(s, frame()) == "ok"
    assert len(tp.frames) == 1 and P.unpack_header(tp.frames[0]).device_id == a
    # big kadr faqat ko'rayotgan ustozga
    await hub.teacher_command(viewer, {"type": "view", "device_id": a})
    assert hub.agent_frame(s, frame(P.KIND_BIG)) == "ok"
    assert len(tv.frames) == 2 and len(tp.frames) == 1
    # dars tugadi → kadrlar to'xtaydi, xotira tozalanadi
    await hub.stop_lesson()
    assert hub.thumbs == {}
    assert tp.last("frames_clear") is not None
    assert pa.last("lesson")["active"] is False and pa.last("mode")["mode"] == P.MODE_IDLE
    assert hub.agent_frame(s, frame()) == "no_lesson"
    assert len(tp.frames) == 1


async def test_frame_too_big_and_bad(hub):
    a = await add_device(hub)
    s = hub.agent_connected(a, FakePeer())
    await hub.start_lesson()
    assert hub.agent_frame(s, frame(size=P.MAX_FRAME_BYTES)) == "too_big"
    assert hub.agent_frame(s, b"\x09" * 50) == "bad"


async def test_frame_rate_limit(hub, clock):
    a = await add_device(hub)
    s = hub.agent_connected(a, FakePeer())
    await hub.start_lesson()
    results = [hub.agent_frame(s, frame()) for _ in range(30)]
    assert results.count("ok") <= 13 and "rate" in results


async def test_message_rate_limit_closes(hub):
    a = await add_device(hub)
    pa = FakePeer()
    s = hub.agent_connected(a, pa)
    for _ in range(300):
        await hub.agent_text(s, {"type": "hb"})
    assert len(pa.of_type("hb_ack")) <= 25
    assert pa.closed and pa.close_code == P.CLOSE_RATE


async def test_lock_persists_across_reconnect(hub):
    a = await add_device(hub)
    pa = FakePeer()
    s = hub.agent_connected(a, pa)
    assert hub.set_locked(a, True) == "Dars boshlanmagan"
    await hub.start_lesson()
    assert hub.set_locked(a, True) is None
    assert pa.last("lock") == {"type": "lock", "locked": True}
    hub.agent_disconnected(s)
    p2 = FakePeer()
    hub.agent_connected(a, p2)
    assert p2.last("welcome")["locked"] is True
    # dars tugasa hammasi ochiladi
    await hub.stop_lesson()
    assert p2.last("lock") == {"type": "lock", "locked": False}
    assert hub.locked == set()


async def test_lock_offline_device_applies_on_connect(hub):
    a = await add_device(hub)
    await hub.start_lesson()
    assert hub.set_locked(a, True) is None
    p = FakePeer()
    hub.agent_connected(a, p)
    assert p.last("welcome")["locked"] is True


async def test_lock_all_and_unlock_all(hub):
    ids = [await add_device(hub, f"O'quvchi {i}") for i in range(3)]
    peers = {i: FakePeer() for i in ids}
    for i in ids:
        hub.agent_connected(i, peers[i])
    await hub.start_lesson()
    assert hub.set_locked_all(True) == (3, None)
    assert all(peers[i].last("lock")["locked"] for i in ids)
    hub.set_locked_all(False)
    assert hub.locked == set()


async def test_replaced_connection(hub):
    a = await add_device(hub)
    p1, p2 = FakePeer(), FakePeer()
    s1 = hub.agent_connected(a, p1)
    hub.agent_connected(a, p2)
    assert p1.closed and p1.close_code == P.CLOSE_REPLACED
    hub.agent_disconnected(s1)  # eski ulanish uzilishi yangisini o'chirmasin
    assert a in hub.agents


async def test_revoke_closes_agent(hub):
    a = await add_device(hub)
    p = FakePeer()
    hub.agent_connected(a, p)
    assert await hub.remove_device(a)
    assert p.closed and p.close_code == P.CLOSE_AUTH
    assert a not in hub.devices and not await hub.authenticate_agent(a, "t-Aliyev Vali")


async def test_authenticate_agent(hub):
    a = await add_device(hub)
    assert await hub.authenticate_agent(a, "t-Aliyev Vali")
    assert not await hub.authenticate_agent(a, "wrong")
    assert not await hub.authenticate_agent(str(a), "t-Aliyev Vali")
    assert not await hub.authenticate_agent(9999, "t-Aliyev Vali")


async def test_heartbeat_timeout_and_offline_alert(hub, clock, notifier):
    a = await add_device(hub)
    hub.agent_connected(a, FakePeer())
    b = await add_device(hub, "Kelmagan O'quvchi")  # darsga umuman ulanmagan
    await hub.start_lesson()
    clock.advance(20)
    await hub.tick()
    assert a in hub.agents
    clock.advance(15)  # 35 s heartbeat yo'q
    await hub.tick()
    assert a not in hub.agents
    await hub.tick()
    await hub.alerts.drain()
    assert len(notifier.alerts) == 1  # 35 s offline (last_seen dan) → xabar
    text, dev = notifier.alerts[0]
    assert "Aliyev Vali: agent o'chdi / aloqa uzildi" in text and dev is None
    clock.advance(100)
    await hub.tick()
    await hub.alerts.drain()
    assert len(notifier.alerts) == 1  # takrorlanmaydi, b uchun ham yo'q
    assert b not in hub.seen_in_lesson


async def test_no_offline_alert_outside_lesson(hub, clock, notifier):
    a = await add_device(hub)
    s = hub.agent_connected(a, FakePeer())
    hub.agent_disconnected(s)
    clock.advance(120)
    await hub.tick()
    await hub.alerts.drain()
    assert notifier.alerts == []


async def test_lesson_auto_stop(hub, clock, notifier):
    a = await add_device(hub)
    p = FakePeer()
    s = hub.agent_connected(a, p)
    await hub.start_lesson()
    hub.set_locked(a, True)
    clock.advance(89 * 60)
    await hub.agent_text(s, {"type": "hb"})
    await hub.tick()
    assert hub.lesson_active
    clock.advance(61)
    await hub.agent_text(s, {"type": "hb"})
    await hub.tick()
    await hub.alerts.drain()
    assert not hub.lesson_active
    assert p.last("lock") == {"type": "lock", "locked": False}
    assert any("avtomatik tugatildi" in t for t in notifier.infos)


async def test_alert_dedupe_and_outside_lesson(hub, clock, notifier):
    a = await add_device(hub)
    s = hub.agent_connected(a, FakePeer())
    alert = {"type": "alert", "kind": "blocked", "match": "youtube", "title": "YouTube - Chrome", "process": "chrome.exe"}
    await hub.agent_text(s, alert)  # dars yo'q → rad
    await hub.alerts.drain()
    assert notifier.alerts == []
    await hub.start_lesson()
    await hub.agent_text(s, alert)
    await hub.agent_text(s, alert)  # 60 s ichida takror → tashlanadi
    await hub.alerts.drain()
    assert len(notifier.alerts) == 1
    text, dev = notifier.alerts[0]
    assert text.startswith("⚠️ Aliyev Vali: YouTube ochdi (") and dev == a
    clock.advance(61)
    await hub.agent_text(s, alert)
    await hub.alerts.drain()
    assert len(notifier.alerts) == 2


async def test_alert_aggregation(hub, clock, notifier):
    ids = [await add_device(hub, f"O'quvchi {i}") for i in range(8)]
    sessions = [hub.agent_connected(i, FakePeer()) for i in ids]
    await hub.start_lesson()
    for s in sessions:
        await hub.agent_text(s, {"type": "alert", "kind": "blocked", "match": "roblox"})
    await hub.alerts.drain()
    assert len(notifier.alerts) == 5 and notifier.infos == []
    clock.advance(61)
    await hub.tick()
    await hub.alerts.drain()
    assert len(notifier.infos) == 1 and "yana 3 ta" in notifier.infos[0]


async def test_teacher_errors_and_events(hub):
    a = await add_device(hub)
    tp = FakePeer()
    ts = hub.teacher_connected(tp, TEACHER, events=[{"id": 1}])
    assert tp.last("events")["items"] == [{"id": 1}]
    await hub.teacher_command(ts, {"type": "lock", "device_id": a})
    assert tp.last("error")["message"] == "Dars boshlanmagan"
    await hub.teacher_command(ts, {"type": "lesson_start"})
    assert tp.last("state")["lesson"]["active"] is True
    assert "Dars boshlandi" in tp.last("event")["item"]["text"]
    await hub.teacher_command(ts, {"type": "lock", "device_id": 12345})
    assert tp.last("error")["message"] == "Qurilma topilmadi"
    await hub.teacher_command(ts, {"type": "ping"})
    assert tp.last("pong")


async def test_teacher_timeout(hub, clock):
    tp = FakePeer()
    hub.teacher_connected(tp, TEACHER)
    clock.advance(61)
    await hub.tick()
    assert tp.closed and hub.teachers == []


async def test_policy_normalized(hub):
    p = await hub.set_policy({"mode": "whitelist", "blocklist": [" YouTube ", "youtube", ""], "whitelist": ["Code"]})
    assert p == {"mode": "whitelist", "blocklist": ["youtube"], "whitelist": ["code"]}
    p = await hub.set_policy({"mode": "hack"})
    assert p["mode"] == "blocklist"


async def test_whitelist_alert_text_and_bad_kind(hub, notifier):
    a = await add_device(hub)
    s = hub.agent_connected(a, FakePeer())
    tp = FakePeer()
    hub.teacher_connected(tp, TEACHER)
    await hub.start_lesson()
    await hub.agent_text(s, {"type": "alert", "kind": "hack", "match": "x"})
    await hub.agent_text(s, {"type": "alert", "kind": "not_allowed", "match": "notepad.exe",
                             "process": "notepad.exe", "title": "Untitled - Notepad"})
    await hub.alerts.drain()
    assert len(notifier.alerts) == 1
    assert "Aliyev Vali: ruxsat etilmagan dastur — notepad.exe" in notifier.alerts[0][0]
    item = tp.last("event")["item"]
    assert item["kind"] == "alert" and "«Untitled - Notepad»" in item["text"]


async def test_policy_pushed_to_agents(hub):
    a = await add_device(hub)
    p = FakePeer()
    hub.agent_connected(a, p)
    assert p.last("welcome")["policy"]["mode"] == "blocklist"
    await hub.set_policy({"mode": "whitelist", "blocklist": [], "whitelist": ["code"]})
    assert p.last("policy") == {"type": "policy", "mode": "whitelist", "blocklist": [], "whitelist": ["code"]}


async def _restart(hub, clock, notifier):
    from server.hub import Hub
    await hub.alerts.drain()  # fon yozuvlari tugasin
    h2 = Hub(hub.db, hub.settings, notifier, clock=clock)
    await h2.load()
    return h2


async def test_lesson_and_locks_survive_server_restart(hub, clock, notifier):
    a = await add_device(hub, "Aliyev Vali")
    b = await add_device(hub, "Karimova Zuhra")
    await hub.start_lesson()
    hub.set_locked(a, True)
    ends = hub.lesson_ends
    clock.advance(600)
    h2 = await _restart(hub, clock, notifier)
    assert h2.lesson_active and h2.lesson_ends == ends and h2.locked == {a}
    p = FakePeer()
    h2.agent_connected(a, p)
    w = p.last("welcome")
    assert w["locked"] is True and w["lesson"]["active"] and 0 < w["lesson"]["remaining_s"] <= 80 * 60
    # dars tugadi → qayta ishga tushganda tiklanmaydi
    await h2.stop_lesson()
    h3 = await _restart(h2, clock, notifier)
    assert not h3.lesson_active and h3.locked == set()
    assert b in h3.devices


async def test_expired_lesson_not_restored(hub, clock, notifier):
    a = await add_device(hub)
    await hub.start_lesson()
    hub.set_locked(a, True)
    clock.advance(91 * 60)  # server o'chiq paytida muddat o'tdi
    h2 = await _restart(hub, clock, notifier)
    assert not h2.lesson_active and h2.locked == set()


async def test_card_alert_state(hub):
    """Panel kartasida "taqiqlangan ilova" belgisi: oxirgi alert device_list da, dars tugasa tozalanadi."""
    a = await add_device(hub)
    s = hub.agent_connected(a, FakePeer())
    await hub.start_lesson()
    tp = FakePeer()
    hub.teacher_connected(tp, TEACHER)
    await hub.agent_text(s, {"type": "alert", "kind": "blocked", "match": "youtube", "title": "Cats - YouTube"})
    d = tp.last("state")["devices"][0]
    assert d["alert"]["label"] == "YouTube" and d["alert"]["ts"] == hub.clock()
    await hub.stop_lesson()
    assert tp.last("state")["devices"][0]["alert"] is None
