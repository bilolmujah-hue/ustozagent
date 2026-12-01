"""Hub — serverning xotiradagi jonli holati va barcha biznes-mantiq.

Hub tarmoqni kutmaydi: peer.send_* faqat navbatga qo'yadi. Shuning uchun deyarli hamma metod sinxron,
faqat bazaga yozadiganlari async. Testlarda soxta peer va soxta soat ishlatiladi.
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from datetime import datetime

from shared.protocol import (
    CLOSE_AUTH, CLOSE_RATE, CLOSE_REPLACED, CLOSE_TIMEOUT, KIND_THUMB, MAX_FRAME_BYTES,
    MODE_BIG, MODE_IDLE, MODE_THUMB, OFFLINE_AFTER_S, restamp, unpack_header,
)

from .alerts import AlertManager, LogNotifier, Notifier, pretty_label
from .auth import Teacher, token_matches
from .config import Settings
from .db import DEFAULT_POLICY, Database
from .peers import Peer
from .ratelimit import TokenBucket

log = logging.getLogger(__name__)

TEACHER_TIMEOUT_S = 60.0
MAX_RATE_VIOLATIONS = 200
POLICY_MAX_ITEMS = 200
POLICY_ITEM_MAX_LEN = 64


@dataclass
class DeviceInfo:
    name: str
    platform: str = "windows"


@dataclass
class AgentSession:
    device_id: int
    peer: Peer
    platform: str
    ip: str
    last_seen: float
    mode: str = MODE_IDLE
    reported_locked: bool | None = None
    msg_bucket: TokenBucket = field(default_factory=lambda: TokenBucket(5, 20))
    frame_bucket: TokenBucket = field(default_factory=lambda: TokenBucket(6, 12))


@dataclass(eq=False)
class TeacherSession:
    peer: Peer
    teacher: Teacher
    last_seen: float
    viewing: int | None = None
    bucket: TokenBucket = field(default_factory=lambda: TokenBucket(20, 40))


def normalize_name(name: str) -> str:
    return " ".join(str(name or "").split())[:64]


def normalize_policy(raw) -> dict:
    raw = raw if isinstance(raw, dict) else {}

    def clean(items) -> list[str]:
        out: list[str] = []
        for x in items if isinstance(items, list) else []:
            s = " ".join(str(x).split()).lower()[:POLICY_ITEM_MAX_LEN]
            if s and s not in out:
                out.append(s)
        return out[:POLICY_MAX_ITEMS]

    mode = raw.get("mode") if raw.get("mode") in ("blocklist", "whitelist") else "blocklist"
    blocklist = clean(raw.get("blocklist")) if "blocklist" in raw else list(DEFAULT_POLICY["blocklist"])
    return {"mode": mode, "blocklist": blocklist, "whitelist": clean(raw.get("whitelist"))}


class Hub:
    def __init__(self, db: Database, settings: Settings, notifier: Notifier | None = None, clock=time.time):
        self.db = db
        self.settings = settings
        self.clock = clock
        self.notifier = notifier or LogNotifier()
        self.alerts = AlertManager(self.notifier, clock=clock)
        self.devices: dict[int, DeviceInfo] = {}
        self.agents: dict[int, AgentSession] = {}
        self.teachers: list[TeacherSession] = []
        self.locked: set[int] = set()
        self.thumbs: dict[int, bytes] = {}
        self.lesson_started: float | None = None
        self.lesson_ends: float | None = None
        self.policy: dict = normalize_policy(DEFAULT_POLICY)
        self.offline_since: dict[int, float] = {}
        self.seen_in_lesson: set[int] = set()
        self.offline_notified: set[int] = set()

    async def load(self) -> None:
        for d in await self.db.list_devices():
            self.devices[d.id] = DeviceInfo(d.name, d.platform)
        self.policy = normalize_policy(await self.db.get_setting("policy", DEFAULT_POLICY))
        await self._restore_live()

    # ------------------------------------------------------------------ dars holatini saqlash
    # Server qayta ishga tushsa (redeploy/crash) dars va bloklashlar tiklanadi. Kadrlar saqlanmaydi.
    async def _restore_live(self) -> None:
        live = await self.db.get_setting("live", None)
        if not isinstance(live, dict):
            return
        started, ends = live.get("lesson_started"), live.get("lesson_ends")
        if not isinstance(started, (int, float)) or not isinstance(ends, (int, float)) or ends <= self.clock():
            if started is not None:
                await self.db.set_setting("live", {})
            return
        self.lesson_started, self.lesson_ends = float(started), float(ends)
        self.locked = {d for d in live.get("locked") or [] if d in self.devices}
        log.info("dars holati tiklandi: %d daqiqa qoldi, %d ta qurilma bloklangan",
                 int((ends - self.clock()) // 60), len(self.locked))

    def _save_live(self) -> None:
        state = {"lesson_started": self.lesson_started, "lesson_ends": self.lesson_ends,
                 "locked": sorted(self.locked)} if self.lesson_active else {}
        self.alerts.spawn(self.db.set_setting("live", state))

    # ------------------------------------------------------------------ yordamchilar
    @property
    def lesson_active(self) -> bool:
        return self.lesson_started is not None

    def hm(self, ts: float | None = None) -> str:
        return datetime.fromtimestamp(self.clock() if ts is None else ts, self.settings.tz).strftime("%H:%M")

    def name_of(self, device_id: int) -> str:
        info = self.devices.get(device_id)
        return info.name if info else f"#{device_id}"

    def lesson_for_agent(self) -> dict:
        if not self.lesson_active:
            return {"active": False, "remaining_s": None}
        return {"active": True, "remaining_s": max(0, int(self.lesson_ends - self.clock()))}

    def desired_mode(self, device_id: int) -> str:
        if not self.lesson_active or not self.teachers:
            return MODE_IDLE
        if any(t.viewing == device_id for t in self.teachers):
            return MODE_BIG
        return MODE_THUMB

    def recompute_modes(self) -> None:
        for s in self.agents.values():
            mode = self.desired_mode(s.device_id)
            if mode != s.mode:
                s.mode = mode
                s.peer.send_json({"type": "mode", "mode": mode})

    def device_list(self) -> list[dict]:
        items = [
            {"id": did, "name": info.name, "platform": info.platform,
             "online": did in self.agents, "locked": did in self.locked}
            for did, info in self.devices.items()
        ]
        return sorted(items, key=lambda d: (d["name"].lower(), d["id"]))

    def state_message(self, teacher: Teacher | None = None) -> dict:
        msg = {
            "type": "state",
            "lesson": {"active": self.lesson_active, "started_at": self.lesson_started,
                       "ends_at": self.lesson_ends},
            "devices": self.device_list(),
            "policy": self.policy,
            "server_time": self.clock(),
        }
        if teacher:
            msg["me"] = {"id": teacher.id, "name": teacher.name}
        return msg

    def broadcast_state(self) -> None:
        for t in self.teachers:
            t.peer.send_json(self.state_message(t.teacher))

    def broadcast_teachers(self, msg: dict) -> None:
        for t in self.teachers:
            t.peer.send_json(msg)

    async def add_event(self, kind: str, text: str, device_id: int | None = None) -> dict:
        ts = self.clock()
        event_id = await self.db.add_event(kind, text, device_id, ts)
        item = {"id": event_id, "ts": ts, "device_id": device_id, "kind": kind, "text": text}
        self.broadcast_teachers({"type": "event", "item": item})
        return item

    # ------------------------------------------------------------------ qurilmalar
    async def enroll(self, name: str, token_hash: str, platform: str) -> int:
        name = normalize_name(name)
        device_id = await self.db.add_device(name, token_hash, platform)
        self.devices[device_id] = DeviceInfo(name, platform)
        self.broadcast_state()
        await self.add_event("enroll", f"Yangi qurilma ro'yxatdan o'tdi: {name}", device_id)
        return device_id

    async def rename_device(self, device_id: int, name: str) -> bool:
        name = normalize_name(name)
        if not name or device_id not in self.devices:
            return False
        await self.db.rename_device(device_id, name)
        self.devices[device_id].name = name
        s = self.agents.get(device_id)
        if s:
            s.peer.send_json({"type": "name", "name": name})
        self.broadcast_state()
        return True

    async def remove_device(self, device_id: int) -> bool:
        """Revoke: qatorni o'chiramiz — token darhol yaroqsiz bo'ladi."""
        if not await self.db.delete_device(device_id):
            return False
        name = self.name_of(device_id)
        self.devices.pop(device_id, None)
        if device_id in self.locked:
            self.locked.discard(device_id)
            self._save_live()
        self.thumbs.pop(device_id, None)
        s = self.agents.pop(device_id, None)
        if s:
            s.peer.close(CLOSE_AUTH, "revoked")
        for t in self.teachers:
            if t.viewing == device_id:
                t.viewing = None
        self.broadcast_state()
        await self.add_event("revoke", f"Qurilma o'chirildi: {name}", None)
        return True

    async def set_policy(self, raw: dict) -> dict:
        self.policy = normalize_policy(raw)
        await self.db.set_setting("policy", self.policy)
        for s in self.agents.values():
            s.peer.send_json({"type": "policy", **self.policy})
        self.broadcast_state()
        return self.policy

    # ------------------------------------------------------------------ agentlar
    async def authenticate_agent(self, device_id, token) -> bool:
        if not isinstance(device_id, int) or not isinstance(token, str):
            return False
        device = await self.db.get_device(device_id)
        return bool(device) and token_matches(token, device.token_hash)

    def agent_connected(self, device_id: int, peer: Peer, platform: str = "windows", ip: str = "?") -> AgentSession:
        old = self.agents.get(device_id)
        if old:
            old.peer.close(CLOSE_REPLACED, "replaced")
        s = AgentSession(device_id, peer, platform, ip, last_seen=self.clock())
        self.agents[device_id] = s
        info = self.devices.setdefault(device_id, DeviceInfo(f"#{device_id}", platform))
        info.platform = platform
        self.offline_since.pop(device_id, None)
        if self.lesson_active:
            self.seen_in_lesson.add(device_id)
        s.mode = self.desired_mode(device_id)
        peer.send_json({
            "type": "welcome", "device_id": device_id, "name": info.name,
            "lesson": self.lesson_for_agent(),
            "locked": self.lesson_active and device_id in self.locked,
            "mode": s.mode, "policy": self.policy,
        })
        self.broadcast_state()
        if device_id in self.offline_notified:
            self.offline_notified.discard(device_id)
            self.alerts.spawn(self.add_event("online", f"{info.name}: qayta ulandi ({self.hm()})", device_id))
        return s

    def agent_disconnected(self, s: AgentSession, at: float | None = None) -> None:
        if self.agents.get(s.device_id) is not s:
            return  # allaqachon almashtirilgan yoki o'chirilgan
        del self.agents[s.device_id]
        if self.lesson_active:
            self.offline_since[s.device_id] = self.clock() if at is None else at
        # viewing saqlanadi: agent qayta ulansa big rejim davom etadi
        self.broadcast_state()

    async def agent_text(self, s: AgentSession, msg: dict) -> None:
        s.last_seen = self.clock()
        if not s.msg_bucket.allow():
            if s.msg_bucket.violations > MAX_RATE_VIOLATIONS:
                s.peer.close(CLOSE_RATE, "rate limit")
            return
        kind = msg.get("type")
        if kind == "hb":
            s.peer.send_json({"type": "hb_ack", "t": self.clock()})
        elif kind == "status":
            s.reported_locked = bool(msg.get("locked"))
        elif kind == "alert":
            if self.lesson_active:  # dars tashqarisida alert qabul qilinmaydi
                await self.handle_agent_alert(s, msg)

    def agent_frame(self, s: AgentSession, data: bytes) -> str:
        """Kadrni ustozlarga uzatadi. Natija: ok / too_big / no_lesson / bad / rate."""
        s.last_seen = self.clock()
        if len(data) > MAX_FRAME_BYTES:
            return "too_big"
        if not self.lesson_active:
            return "no_lesson"
        hdr = unpack_header(data)
        if hdr is None:
            return "bad"
        if not s.frame_bucket.allow():
            if s.frame_bucket.violations > MAX_RATE_VIOLATIONS:
                s.peer.close(CLOSE_RATE, "rate limit")
            return "rate"
        out = restamp(data, s.device_id)
        if hdr.kind == KIND_THUMB:
            self.thumbs[s.device_id] = out  # faqat xotirada, faqat oxirgisi
            for t in self.teachers:
                t.peer.send_frame(out)
        else:
            for t in self.teachers:
                if t.viewing == s.device_id:
                    t.peer.send_frame(out)
        return "ok"

    async def handle_agent_alert(self, s: AgentSession, msg: dict) -> None:
        kind = msg.get("kind")
        if kind not in ("blocked", "not_allowed"):
            return
        match = str(msg.get("match") or "")[:POLICY_ITEM_MAX_LEN]
        process = str(msg.get("process") or "")[:100]
        title = str(msg.get("title") or "")[:200]
        key = (s.device_id, kind, (match or process).lower())
        if not self.alerts.accept(key):  # server tomondagi dedupe
            return
        name = self.name_of(s.device_id)
        if kind == "blocked":
            text = f"{name}: {pretty_label(match)} ochdi"
        else:
            text = f"{name}: ruxsat etilmagan dastur — {process or title or '?'}"
        detail = f" — «{title[:80]}»" if title else ""
        await self.add_event("alert", text + detail, s.device_id)
        self.alerts.submit("app", f"⚠️ {text} ({self.hm()})", s.device_id)

    # ------------------------------------------------------------------ ustozlar
    def teacher_connected(self, peer: Peer, teacher: Teacher, events: list[dict] | None = None) -> TeacherSession:
        ts = TeacherSession(peer, teacher, last_seen=self.clock())
        self.teachers.append(ts)
        peer.send_json(self.state_message(teacher))
        peer.send_json({"type": "events", "items": events or []})
        if self.lesson_active:
            for frame in self.thumbs.values():
                peer.send_frame(frame)
        self.recompute_modes()
        return ts

    def teacher_disconnected(self, ts: TeacherSession) -> None:
        if ts in self.teachers:
            self.teachers.remove(ts)
            self.recompute_modes()

    async def teacher_command(self, ts: TeacherSession, msg: dict) -> None:
        ts.last_seen = self.clock()
        if not ts.bucket.allow():
            if ts.bucket.violations > MAX_RATE_VIOLATIONS:
                ts.peer.close(CLOSE_RATE, "rate limit")
            return
        kind = msg.get("type")
        err: str | None = None
        if kind == "ping":
            ts.peer.send_json({"type": "pong", "t": self.clock()})
        elif kind == "lesson_start":
            if not await self.start_lesson(ts.teacher.name):
                err = "Dars allaqachon boshlangan"
        elif kind == "lesson_stop":
            if not await self.stop_lesson("teacher"):
                err = "Dars boshlanmagan"
        elif kind in ("lock", "unlock"):
            err = self.set_locked(msg.get("device_id"), kind == "lock")
        elif kind in ("lock_all", "unlock_all"):
            err = self.set_locked_all(kind == "lock_all")[1]
        elif kind == "view":
            did = msg.get("device_id")
            ts.viewing = did if isinstance(did, int) and did in self.devices else None
            self.recompute_modes()
        if err:
            ts.peer.send_json({"type": "error", "message": err})

    # ------------------------------------------------------------------ dars va bloklash
    async def start_lesson(self, by: str = "") -> bool:
        if self.lesson_active:
            return False
        now = self.clock()
        self.lesson_started = now
        self.lesson_ends = now + self.settings.lesson_max_minutes * 60
        self.locked.clear()
        self.thumbs.clear()
        self.offline_since.clear()
        self.offline_notified.clear()
        self.seen_in_lesson = set(self.agents)
        self.alerts.reset()
        lesson = self.lesson_for_agent()
        for s in self.agents.values():
            s.peer.send_json({"type": "lesson", **lesson})
        self.recompute_modes()
        self.broadcast_state()
        self._save_live()
        await self.add_event("lesson", f"Dars boshlandi ({self.hm(now)})" + (f" — {by}" if by else ""))
        return True

    async def stop_lesson(self, reason: str = "teacher") -> bool:
        if not self.lesson_active:
            return False
        self.lesson_started = self.lesson_ends = None
        unlocked = len(self.locked)
        self.locked.clear()
        self.thumbs.clear()  # dars tugadi — xotiradagi kadrlar o'chiriladi
        self.offline_since.clear()
        self.offline_notified.clear()
        self.seen_in_lesson.clear()
        self.alerts.reset()
        for t in self.teachers:
            t.viewing = None
        for s in self.agents.values():
            s.mode = MODE_IDLE
            s.peer.send_json({"type": "lesson", "active": False, "remaining_s": None})
            s.peer.send_json({"type": "lock", "locked": False})
            s.peer.send_json({"type": "mode", "mode": MODE_IDLE})
        self.broadcast_teachers({"type": "frames_clear"})
        self.broadcast_state()
        self._save_live()
        if reason == "auto":
            text = (f"⏰ Dars avtomatik tugatildi ({self.settings.lesson_max_minutes} daqiqa o'tdi). "
                    "Barcha qurilmalar ochildi.")
            self.alerts.spawn(self.notifier.info(text))
        else:
            text = f"Dars tugadi ({self.hm()})" + (f", {unlocked} ta qurilma ochildi" if unlocked else "")
        await self.add_event("lesson", text)
        return True

    def set_locked(self, device_id, locked: bool) -> str | None:
        """Xato bo'lsa matn qaytaradi."""
        if not self.lesson_active:
            return "Dars boshlanmagan"
        if not isinstance(device_id, int) or device_id not in self.devices:
            return "Qurilma topilmadi"
        if locked:
            self.locked.add(device_id)
        else:
            self.locked.discard(device_id)
        s = self.agents.get(device_id)
        if s:
            s.peer.send_json({"type": "lock", "locked": locked})
        self.broadcast_state()
        self._save_live()
        return None

    def set_locked_all(self, locked: bool) -> tuple[int, str | None]:
        if not self.lesson_active:
            return 0, "Dars boshlanmagan"
        ids = list(self.devices)
        for did in ids:
            if locked:
                self.locked.add(did)
            else:
                self.locked.discard(did)
            s = self.agents.get(did)
            if s:
                s.peer.send_json({"type": "lock", "locked": locked})
        self.broadcast_state()
        self._save_live()
        return len(ids), None

    # ------------------------------------------------------------------ davriy tekshiruv
    async def tick(self) -> None:
        now = self.clock()
        # 1) heartbeat yo'q agentlar → offline
        for s in list(self.agents.values()):
            if now - s.last_seen > OFFLINE_AFTER_S:
                log.info("agent %s heartbeat timeout", s.device_id)
                s.peer.close(CLOSE_TIMEOUT, "heartbeat timeout")
                self.agent_disconnected(s, at=s.last_seen)
        # 2) javobsiz ustoz ulanishlari
        for t in list(self.teachers):
            if now - t.last_seen > TEACHER_TIMEOUT_S:
                t.peer.close(CLOSE_TIMEOUT, "timeout")
                self.teacher_disconnected(t)
        # 3) dars vaqtida 30 s dan ko'p offline → Telegram
        if self.lesson_active:
            for did, since in list(self.offline_since.items()):
                if (did in self.seen_in_lesson and did not in self.offline_notified
                        and did in self.devices and now - since > OFFLINE_AFTER_S):
                    self.offline_notified.add(did)
                    text = f"{self.name_of(did)}: agent o'chdi / aloqa uzildi ({self.hm(since)})"
                    await self.add_event("offline", text, did)
                    self.alerts.submit("offline", f"⚠️ {text}", None)
        # 4) xavfsizlik: dars LESSON_MAX_MINUTES dan oshsa avtomatik tugaydi
        if self.lesson_active and now >= self.lesson_ends:
            await self.stop_lesson("auto")
        # 5) yig'ilgan alertlar
        self.alerts.flush()

    async def shutdown(self) -> None:
        for s in list(self.agents.values()):
            s.peer.close(1001, "server shutdown")
        for t in list(self.teachers):
            t.peer.close(1001, "server shutdown")
        await self.alerts.drain()
