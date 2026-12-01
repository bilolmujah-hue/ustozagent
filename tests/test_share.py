"""Ustoz ekranini ulashish: marshrut, maqsadlar, thumbnail tejash, to'xtash holatlari, bot buyrug'i."""
from server import commands as cmd
from server.auth import Teacher, hash_token
from server.peers import WsPeer
from shared import protocol as P

from .conftest import FakePeer

T1, T2 = Teacher(111, "Ustoz", via="browser"), Teacher(222, "Ikkinchi ustoz", via="browser")


def share_frame(size=1000, w=1600, h=900) -> bytes:
    return P.pack_frame(P.KIND_SHARE, 0, w, h, b"\xff\xd8" + b"s" * size)


async def setup(hub, n=3):
    ids, peers, sessions = [], [], []
    for i in range(n):
        did = await hub.enroll(f"O'quvchi {i}", hash_token(f"t{i}"), "windows")
        p = FakePeer()
        sessions.append(hub.agent_connected(did, p))
        ids.append(did)
        peers.append(p)
    await hub.start_lesson()
    tp = FakePeer()
    ts = hub.teacher_connected(tp, T1)
    return ids, peers, sessions, tp, ts


async def test_share_to_all_and_thumbs_paused(hub):
    ids, peers, sessions, tp, ts = await setup(hub)
    assert all(s.mode == P.MODE_THUMB for s in sessions)
    await hub.teacher_command(ts, {"type": "share_start", "targets": "all"})
    assert all(p.last("share") == {"type": "share", "active": True} for p in peers)
    assert all(s.mode == P.MODE_IDLE for s in sessions), "ulashish paytida thumbnail yuborilmasin"
    st = tp.last("state")["share"]
    assert st["active"] and st["mine"] and st["targets"] == "all" and st["online"] == 3 and st["viewers"] == 0
    assert hub.teacher_frame(ts, share_frame()) == "ok"
    assert all(len(p.shares) == 1 and P.unpack_header(p.shares[0]).kind == P.KIND_SHARE for p in peers)
    # agent oynani ko'rsatdi → "nechta notebook ko'rmoqda"
    for s in sessions[:2]:
        await hub.agent_text(s, {"type": "share_status", "showing": True})
    assert tp.last("state")["share"]["viewers"] == 2
    # ustoz istasa thumbnail yoqiladi
    await hub.teacher_command(ts, {"type": "share_thumbs", "on": True})
    assert all(s.mode == P.MODE_THUMB for s in sessions)
    await hub.teacher_command(ts, {"type": "share_stop"})
    assert all(p.last("share") == {"type": "share", "active": False} for p in peers)
    assert hub.share is None and not tp.last("state")["share"]["active"]
    assert hub.teacher_frame(ts, share_frame()) == "no_share"


async def test_share_selected_targets_and_update(hub):
    ids, peers, sessions, tp, ts = await setup(hub)
    await hub.teacher_command(ts, {"type": "share_start", "targets": [ids[0], ids[2]]})
    assert peers[1].last("share") is None
    assert sessions[1].mode == P.MODE_THUMB and sessions[0].mode == P.MODE_IDLE
    hub.teacher_frame(ts, share_frame())
    assert len(peers[0].shares) == 1 and peers[1].shares == [] and len(peers[2].shares) == 1
    # maqsadlarni o'zgartirish: 0 chiqadi, 1 qo'shiladi (oxirgi kadr darhol)
    await hub.teacher_command(ts, {"type": "share_start", "targets": [ids[1], ids[2]]})
    assert peers[0].last("share")["active"] is False and peers[1].last("share")["active"] is True
    assert len(peers[1].shares) == 1 and sessions[0].mode == P.MODE_THUMB
    await hub.teacher_command(ts, {"type": "share_start", "targets": []})
    assert tp.last("error")["message"] == "Hech kim tanlanmagan"


async def test_share_late_agent_gets_last_frame(hub):
    ids, peers, sessions, tp, ts = await setup(hub, 1)
    await hub.teacher_command(ts, {"type": "share_start", "targets": "all"})
    hub.teacher_frame(ts, share_frame())
    late = await hub.enroll("Kech qolgan", hash_token("late"), "windows")
    p = FakePeer()
    s = hub.agent_connected(late, p)
    assert p.last("share")["active"] and len(p.shares) == 1 and s.mode == P.MODE_IDLE
    # qayta ulangan agent ham
    hub.agent_disconnected(sessions[0])
    p2 = FakePeer()
    hub.agent_connected(ids[0], p2)
    assert p2.last("share")["active"] and len(p2.shares) == 1


async def test_share_stops_on_teacher_disconnect_lesson_end_and_bot(hub):
    ids, peers, sessions, tp, ts = await setup(hub, 2)
    await hub.teacher_command(ts, {"type": "share_start", "targets": "all"})
    hub.teacher_disconnected(ts)  # ustoz brauzeri uzildi
    assert hub.share is None and all(p.last("share")["active"] is False for p in peers)
    ts2 = hub.teacher_connected(FakePeer(), T1)
    await hub.teacher_command(ts2, {"type": "share_start", "targets": "all"})
    assert await cmd.stop_share_command(hub) == "⏹ Ekran ulashish to'xtatildi. O'quvchilar ekranidagi oyna yopildi."
    assert hub.share is None and await cmd.stop_share_command(hub) == "Hozir ekran ulashilmayapti."
    await hub.teacher_command(ts2, {"type": "share_start", "targets": "all"})
    await hub.stop_lesson()
    assert hub.share is None and all(p.last("share")["active"] is False for p in peers)
    await hub.alerts.drain()
    texts = [e["text"] for e in await hub.db.recent_events(20) if e["kind"] == "share"]
    assert any("ustoz brauzeri uzildi" in t for t in texts) and any("bot orqali" in t for t in texts)
    assert any("dars tugadi" in t for t in texts)


async def test_share_rules(hub):
    ids, peers, sessions, tp, ts = await setup(hub, 1)
    other = hub.teacher_connected(FakePeer(), T2)
    await hub.teacher_command(ts, {"type": "share_start", "targets": "all"})
    op = other.peer
    await hub.teacher_command(other, {"type": "share_start", "targets": "all"})
    assert op.last("error")["message"] == "Ustoz ekranini ulashmoqda"
    assert hub.teacher_frame(other, share_frame()) == "no_share"  # faqat ulashayotgan ustoz kadri
    await hub.teacher_command(other, {"type": "share_stop"})
    assert hub.share is not None
    assert hub.teacher_frame(ts, share_frame(size=P.MAX_SHARE_BYTES)) == "too_big"
    assert hub.teacher_frame(ts, P.pack_frame(P.KIND_THUMB, 0, 10, 10, b"x" * 20)) == "bad"
    # agent ustoz kadrini yubora olmaydi
    assert hub.agent_frame(sessions[0], share_frame(size=100)) == "bad"
    # rate limit: 12 dan ortiq kadr birdan — tashlanadi
    results = [hub.teacher_frame(ts, share_frame(size=10)) for _ in range(30)]
    assert "rate" in results
    await hub.stop_lesson()
    await hub.teacher_command(ts, {"type": "share_start", "targets": "all"})
    assert tp.last("error")["message"] == "Avval darsni boshlang"


async def test_pending_agent_never_gets_share(hub):
    ids, peers, sessions, tp, ts = await setup(hub, 1)
    pid = await hub.enroll("Kutayotgan", hash_token("p"), "windows", approved=False)
    pp = FakePeer()
    hub.agent_connected(pid, pp)
    await hub.teacher_command(ts, {"type": "share_start", "targets": "all"})
    hub.teacher_frame(ts, share_frame())
    assert pp.last("share") is None and pp.shares == []


class _WS:
    def __init__(self):
        self.sent = []

    async def send_bytes(self, b):
        self.sent.append(b)

    async def send_text(self, t):
        self.sent.append(t)


async def test_peer_share_latest_only():
    """Sekin agent: navbatda faqat eng oxirgi kadr turadi (eski kadrlar to'planib qolmaydi)."""
    import asyncio
    ws = _WS()
    peer = WsPeer(ws)
    for i in range(5):
        peer.send_share(bytes([i]) * 20)
    peer.close()
    await asyncio.wait_for(peer.writer(), 2)
    assert ws.sent == [bytes([4]) * 20] and peer.dropped_frames == 4
