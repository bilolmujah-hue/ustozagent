"""3-bosqich: ekran ulashish ishonchliligi va xavfsizlik (60 s ichida avtomatik ochilish)."""
import logging

from server.auth import Teacher, hash_token
from server.hub import SHARE_RESEND_MAX
from shared import protocol as P

from .conftest import FakePeer


def share_frame() -> bytes:
    return P.pack_frame(P.KIND_SHARE, 0, 64, 36, b"\xff\xd8" + b"s" * 40)


async def _sharing(hub, clock, n=2):
    ids = [await hub.enroll(f"O'quvchi {i}", hash_token(str(i)), "windows") for i in range(n)]
    peers = [FakePeer() for _ in ids]
    for d, p in zip(ids, peers):
        hub.agent_connected(d, p)
    tp = FakePeer()
    ts = hub.teacher_connected(tp, Teacher(111, "Ustoz"))
    await hub.start_lesson("Ustoz")
    await hub.teacher_command(ts, {"type": "share_start", "targets": "all"})
    assert hub.teacher_frame(ts, share_frame()) == "ok"
    return ids, peers, ts


async def test_old_agent_gets_share_frame_again(hub, clock):
    """v1.2.0 agent oyna ochilishidan oldin kelgan kadrni tashlab yuboradi va "shown" yubormaydi →
    server oxirgi kadrni qayta yuboradi (statik slaydda ham o'quvchi ustoz ekranini ko'radi)."""
    ids, peers, ts = await _sharing(hub, clock)
    old, new = peers
    sessions = {d: hub.agents[d] for d in ids}
    await hub.agent_text(sessions[ids[1]], {"type": "share_status", "showing": True, "shown": True})  # yangi agent
    base_old, base_new = len(old.shares), len(new.shares)
    for _ in range(10):
        clock.advance(2)
        for s in sessions.values():
            s.last_seen = clock()
        await hub.tick()
    assert len(old.shares) - base_old == SHARE_RESEND_MAX  # cheklangan: cheksiz trafik yo'q
    assert len(new.shares) == base_new                      # tasdiqlagan agentga qo'shimcha kadr yo'q


async def test_teacher_gone_stops_share_within_60s(hub, clock):
    ids, peers, ts = await _sharing(hub, clock, 1)
    clock.advance(61)
    hub.agents[ids[0]].last_seen = clock()
    await hub.tick()
    assert hub.share is None and peers[0].last("share")["active"] is False


# ------------------------------------------------------------------ agent tomoni

class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def _client():
    from agent.client import AgentClient
    from tools.simulate_agents import SimPlatform
    clock = Clock()
    plat = SimPlatform("Test", (1, 2, 3))
    c = AgentClient("http://127.0.0.1:1", 1, "t", plat, clock=clock)
    c.last_rx = clock()
    c._set_lesson(True)
    c._set_lock(True)
    c._set_share(True)
    assert c.locked and c.share_active and plat.locked and plat.share
    return c, plat, clock


def test_agent_silence_closes_share_then_unlocks_within_60s():
    from agent.client import OFFLINE_UNLOCK_S, SHARE_SILENCE_S
    assert OFFLINE_UNLOCK_S <= 60
    c, plat, clock = _client()
    clock.t += SHARE_SILENCE_S - 1
    c.safety_check()
    assert c.share_active and c.locked
    clock.t += 2  # serverdan 20 s dan ko'p xabar yo'q (uzilgan yoki javobsiz ulanish)
    c.safety_check()
    assert not c.share_active and not plat.share and c.locked
    clock.t = 1000.0 + OFFLINE_UNLOCK_S + 1
    c.safety_check()
    assert not c.lesson_active and not c.locked and not plat.locked and not plat.lesson


def test_agent_messages_keep_lesson_alive():
    c, plat, clock = _client()
    for _ in range(20):  # sog' ulanish: har 10 s hb_ack keladi
        clock.t += 10
        c.last_rx = clock()
        c.safety_check()
    assert c.lesson_active and c.locked and c.share_active


def test_agent_lesson_deadline_unlocks_locally():
    """LESSON_MAX_MINUTES: server javob bermasa ham agent o'z muddatida ochiladi."""
    c, plat, clock = _client()
    c.lesson_deadline = clock() + 5
    clock.t += 6
    c.last_rx = clock()
    c.safety_check()
    assert not c.lesson_active and not c.locked and not c.share_active


# ------------------------------------------------------------------ log

def test_login_token_redacted_in_access_log():
    from server.main import RedactSecrets
    rec = logging.LogRecord("uvicorn.access", logging.INFO, __file__, 1, '%s - "%s %s HTTP/%s" %d',
                            ("1.2.3.4:5", "GET", "/auth/login?t=SECRETTOKEN123&x=1", "1.1", 200), None)
    RedactSecrets().filter(rec)
    text = rec.getMessage()
    assert "SECRETTOKEN123" not in text and "/auth/login?t=***&x=1" in text
