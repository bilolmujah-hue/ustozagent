"""Tanlab boshqarish: buyruq faqat ro'yxatdagi qurilmalarga ta'sir qiladi, ro'yxatsiz buyruq — hech kimga."""
import pytest

from server import commands as cmd
from server.auth import Teacher, hash_token
from server.hub import parse_ids

from .conftest import FakePeer

T = Teacher(111, "Ustoz", via="browser")


async def setup(hub, n=3):
    ids, peers = [], []
    for i in range(n):
        did = await hub.enroll(f"O'quvchi {i}", hash_token(f"t{i}"), "windows")
        p = FakePeer()
        hub.agent_connected(did, p)
        ids.append(did)
        peers.append(p)
    await hub.start_lesson()
    tp = FakePeer()
    ts = hub.teacher_connected(tp, T)
    return ids, peers, tp, ts


def locked_flags(tp):
    return {d["id"]: d["locked"] for d in tp.last("state")["devices"]}


@pytest.mark.parametrize("msg,expected", [
    ({"device_ids": [3, 1, 3]}, [3, 1]),
    ({"device_id": 7}, [7]),
    ({}, None),
    ({"device_ids": []}, None),
    ({"device_ids": None}, None),
    ({"device_ids": "all"}, None),
    ({"device_ids": [1, "2"]}, None),
    ({"device_ids": [True]}, None),
    ({"device_id": None}, None),
    ({"device_ids": list(range(201))}, None),
])
def test_parse_ids(msg, expected):
    assert parse_ids(msg) == expected


async def test_lock_one_does_not_touch_others(hub):
    ids, peers, tp, ts = await setup(hub)
    await hub.teacher_command(ts, {"type": "lock", "device_ids": [ids[1]]})
    assert hub.locked == {ids[1]}
    assert peers[1].last("lock") == {"type": "lock", "locked": True}
    assert peers[0].last("lock") is None and peers[2].last("lock") is None
    assert locked_flags(tp) == {ids[0]: False, ids[1]: True, ids[2]: False}
    assert tp.last("done")["message"] == "O'quvchi 1 bloklandi"
    # eski shakl (device_id) ham faqat bittasi
    await hub.teacher_command(ts, {"type": "unlock", "device_id": ids[1]})
    assert hub.locked == set() and peers[0].last("lock") is None


async def test_lock_selected_subset(hub):
    ids, peers, tp, ts = await setup(hub, 4)
    await hub.teacher_command(ts, {"type": "lock", "device_ids": [ids[0], ids[2], 99999]})
    assert hub.locked == {ids[0], ids[2]}
    assert peers[1].last("lock") is None and peers[3].last("lock") is None
    assert tp.last("done")["message"] == "2 ta notebook bloklandi"
    await hub.teacher_command(ts, {"type": "unlock", "device_ids": [ids[2]]})
    assert hub.locked == {ids[0]}


@pytest.mark.parametrize("msg", [
    {"type": "lock"},
    {"type": "lock", "device_ids": []},
    {"type": "lock", "device_ids": "all"},
    {"type": "lock", "device_ids": None},
    {"type": "unlock"},
])
async def test_command_without_list_affects_nobody(hub, msg):
    ids, peers, tp, ts = await setup(hub)
    hub.set_locked(ids[0], True)
    before = [len(p.of_type("lock")) for p in peers]
    await hub.teacher_command(ts, msg)
    assert tp.last("error")["message"] == "Hech kim tanlanmagan"
    assert [len(p.of_type("lock")) for p in peers] == before
    assert hub.locked == {ids[0]}


async def test_lock_all_requires_confirm(hub):
    ids, peers, tp, ts = await setup(hub)
    await hub.teacher_command(ts, {"type": "lock_all"})
    assert tp.last("error")["message"] == "Tasdiq kerak" and hub.locked == set()
    assert all(p.last("lock") is None for p in peers)
    await hub.teacher_command(ts, {"type": "lock_all", "confirm": True})
    assert hub.locked == set(ids) and all(p.last("lock")["locked"] for p in peers)
    await hub.teacher_command(ts, {"type": "unlock_all", "confirm": "yes"})  # faqat aniq true
    assert hub.locked == set(ids)
    await hub.teacher_command(ts, {"type": "unlock_all", "confirm": True})
    assert hub.locked == set()


async def test_share_without_targets_shows_nobody(hub):
    ids, peers, tp, ts = await setup(hub)
    await hub.teacher_command(ts, {"type": "share_start"})
    assert hub.share is None and tp.last("error")
    assert all(p.last("share") is None for p in peers)
    await hub.teacher_command(ts, {"type": "share_start", "targets": [ids[2]]})
    assert peers[2].last("share")["active"] and peers[0].last("share") is None


async def test_bot_lock_single_and_all_prompt(hub):
    ids, peers, tp, ts = await setup(hub)
    r = cmd.lock_command(hub, "O'quvchi 2", True)
    assert r.text == "🔒 O'quvchi 2 bloklandi" and hub.locked == {ids[2]}
    assert peers[0].last("lock") is None and peers[1].last("lock") is None
    r = cmd.lock_command(hub, "o'quvchi", True)  # bir nechta mos — hech kim bloklanmaydi, tanlash taklif qilinadi
    assert r.text.startswith("Bir nechta") and hub.locked == {ids[2]}
    r = cmd.lock_all_prompt(hub, True)  # tasdiqsiz hech narsa qilinmaydi
    assert r.text == "3 ta notebook bloklansinmi?" and hub.locked == {ids[2]}
    assert r.buttons[0][0][1] == "lockall:yes" and r.buttons[0][1][1] == "lockall:no"
    assert cmd.lock_all_command(hub, True).endswith("(3 ta)") and hub.locked == set(ids)
