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
    CLOSE_AUTH, CLOSE_RATE, CLOSE_REJECTED, CLOSE_REPLACED, CLOSE_TIMEOUT, KIND_SHARE, KIND_THUMB, MAX_FRAME_BYTES,
    MAX_SHARE_BYTES, MODE_BIG, MODE_IDLE, MODE_THUMB, OFFLINE_AFTER_S, restamp, unpack_header,
)

from .alerts import AlertManager, LogNotifier, Notifier, pretty_label
from .auth import Teacher, token_matches
from .config import Settings
from .db import DEFAULT_POLICY, STATUS_APPROVED, STATUS_PENDING, Database
from .peers import Peer
from .ratelimit import TokenBucket

log = logging.getLogger(__name__)

TEACHER_TIMEOUT_S = 60.0
MAX_RATE_VIOLATIONS = 200
POLICY_MAX_ITEMS = 200
POLICY_ITEM_MAX_LEN = 64
MAX_PENDING = 40                 # bir vaqtda kutilayotgan so'rovlar (spamdan himoya)
MAX_IDS = 200                    # bitta buyruqdagi device_ids chegarasi
MAX_GROUPS = 50
GROUP_NAME_MAX = 32
PENDING_TTL_S = 24 * 3600        # tasdiqlanmagan so'rov 24 soatdan keyin o'chiriladi


@dataclass
class DeviceInfo:
    name: str
    platform: str = "windows"
    created_at: float = 0.0
    group_id: int | None = None


@dataclass
class AgentSession:
    device_id: int
    peer: Peer
    platform: str
    ip: str
    last_seen: float
    mode: str = MODE_IDLE
    reported_locked: bool | None = None
    approved: bool = True   # False — ustoz tasdig'ini kutmoqda: hech qanday buyruq/kadr yo'q
    msg_bucket: TokenBucket = field(default_factory=lambda: TokenBucket(5, 20))
    frame_bucket: TokenBucket = field(default_factory=lambda: TokenBucket(6, 12))


@dataclass(eq=False)
class TeacherSession:
    peer: Peer
    teacher: Teacher
    last_seen: float
    viewing: int | None = None
    bucket: TokenBucket = field(default_factory=lambda: TokenBucket(20, 40))


@dataclass(eq=False)
class ShareState:
    """Ustoz ekranini ulashish (bitta vaqtda bitta ustoz). Kadr faqat xotirada, ulashish tugasa o'chiriladi."""
    owner: TeacherSession
    targets: set[int] | None          # None — hammaga (dars davomida qo'shilganlar ham)
    started_at: float
    thumbs: bool = False              # ulashish paytida o'quvchilar thumbnail yuborishda davom etsinmi
    frame: bytes | None = None        # oxirgi kadr: kech ulangan agent darhol ko'rsin
    frames: int = 0
    bytes_in: int = 0
    showing: set[int] = field(default_factory=set)  # oynani ko'rsatayotganini tasdiqlagan agentlar
    sent_at: dict[int, float] = field(default_factory=dict)   # agentga "share active" yuborilgan payt
    first_ms: dict[int, int] = field(default_factory=dict)    # buyruqdan o'quvchi ekranida 1-kadrgacha (ms)
    bucket: TokenBucket = field(default_factory=lambda: TokenBucket(8, 16))


def parse_ids(msg: dict) -> list[int] | None:
    """Buyruqdagi qurilmalar ro'yxati: `device_ids: [int, ...]` (yoki eski `device_id: int`).
    Ro'yxat yo'q / bo'sh / noto'g'ri bo'lsa None — bunday buyruq HECH KIMGA ta'sir qilmaydi
    (jim holatda "hammaga" degan xatti-harakat yo'q)."""
    raw = msg.get("device_ids")
    if raw is None and "device_id" in msg:
        raw = [msg.get("device_id")]
    if not isinstance(raw, list) or not raw or len(raw) > MAX_IDS:
        return None
    if not all(isinstance(x, int) and not isinstance(x, bool) for x in raw):
        return None
    return list(dict.fromkeys(raw))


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
        self.devices: dict[int, DeviceInfo] = {}          # faqat tasdiqlangan qurilmalar
        self.agents: dict[int, AgentSession] = {}          # faqat tasdiqlangan ulanishlar
        self.pending: dict[int, DeviceInfo] = {}          # ustoz tasdig'ini kutayotgan qurilmalar
        self.waiting: dict[int, AgentSession] = {}         # kutayotganlarning ulanishlari (faqat heartbeat)
        self._next_cleanup = 0.0
        self.teachers: list[TeacherSession] = []
        self.locked: set[int] = set()
        self.thumbs: dict[int, bytes] = {}
        self.lesson_started: float | None = None
        self.lesson_ends: float | None = None
        self.policy: dict = normalize_policy(DEFAULT_POLICY)
        self.offline_since: dict[int, float] = {}
        self.seen_in_lesson: set[int] = set()
        self.offline_notified: set[int] = set()
        self.share: ShareState | None = None
        self.last_alert: dict[int, dict] = {}    # device_id → {ts, label} (panel kartasida "taqiqlangan ilova")
        # Dars a'zolari: faqat shular darsda. Qolganlar to'liq jim — dars xabari, belgi, kadr, alert yo'q.
        self.members: set[int] = set()
        self.lesson_title: str | None = None     # masalan, guruh nomi ("7-A")
        self.lesson_all = False                  # "hammasi" bilan boshlangan — yangi qabul qilinganlar ham qo'shiladi
        self.groups: dict[int, str] = {}

    async def load(self) -> None:
        self.groups = {g["id"]: g["name"] for g in await self.db.list_groups()}
        for d in await self.db.list_devices():
            target = self.devices if d.status == STATUS_APPROVED else self.pending
            gid = d.group_id if d.group_id in self.groups else None
            target[d.id] = DeviceInfo(d.name, d.platform, d.created_at, gid)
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
        saved = live.get("members")  # eski saqlovda yo'q — hamma a'zo
        self.members = set(self.devices) if saved is None else {d for d in saved if d in self.devices}
        self.lesson_title = live.get("title") if isinstance(live.get("title"), str) else None
        self.lesson_all = bool(live.get("all", saved is None))
        self.locked = {d for d in live.get("locked") or [] if d in self.members}
        log.info("dars holati tiklandi: %d daqiqa qoldi, %d ta qurilma bloklangan",
                 int((ends - self.clock()) // 60), len(self.locked))

    def _save_live(self) -> None:
        state = {"lesson_started": self.lesson_started, "lesson_ends": self.lesson_ends,
                 "locked": sorted(self.locked), "members": sorted(self.members),
                 "title": self.lesson_title, "all": self.lesson_all} if self.lesson_active else {}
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

    def in_lesson(self, device_id: int) -> bool:
        """Qurilma hozirgi darsning a'zosimi. A'zo bo'lmasa — hech narsa olmaydi va yubormaydi."""
        return self.lesson_active and device_id in self.members

    def lesson_for_agent(self, device_id: int) -> dict:
        if not self.in_lesson(device_id):
            return {"active": False, "remaining_s": None}
        return {"active": True, "remaining_s": max(0, int(self.lesson_ends - self.clock()))}

    def desired_mode(self, device_id: int) -> str:
        if not self.in_lesson(device_id) or not self.teachers:
            return MODE_IDLE
        if any(t.viewing == device_id for t in self.teachers):
            return MODE_BIG
        if self.share and not self.share.thumbs and self.share_targets(device_id):
            return MODE_IDLE  # ustoz ekranini ko'rmoqda — trafik tejaladi
        return MODE_THUMB

    def recompute_modes(self) -> None:
        for s in self.agents.values():
            mode = self.desired_mode(s.device_id)
            if mode != s.mode:
                s.mode = mode
                s.peer.send_json({"type": "mode", "mode": mode})

    def device_list(self) -> list[dict]:
        items = [
            {"id": did, "name": info.name, "platform": info.platform, "group_id": info.group_id,
             "online": did in self.agents, "locked": did in self.locked, "alert": self.last_alert.get(did),
             "in_lesson": self.in_lesson(did)}
            for did, info in self.devices.items()
        ]
        return sorted(items, key=lambda d: (d["name"].lower(), d["id"]))

    def pending_list(self) -> list[dict]:
        items = [{"id": did, "name": info.name, "platform": info.platform, "created_at": info.created_at,
                  "online": did in self.waiting} for did, info in self.pending.items()]
        return sorted(items, key=lambda d: d["created_at"])

    def welcome_payload(self, device_id: int) -> dict:
        s = self.agents.get(device_id)
        return {
            "device_id": device_id, "name": self.name_of(device_id), "pending": False,
            "lesson": self.lesson_for_agent(device_id),
            "locked": self.in_lesson(device_id) and device_id in self.locked,
            "mode": s.mode if s else MODE_IDLE, "policy": self.policy,
        }

    def state_message(self, teacher: Teacher | None = None) -> dict:
        msg = {
            "type": "state",
            "lesson": {"active": self.lesson_active, "started_at": self.lesson_started,
                       "ends_at": self.lesson_ends, "title": self.lesson_title,
                       "members": len(self.members) if self.lesson_active else 0},
            "devices": self.device_list(),
            "groups": self.group_list(),
            "pending": self.pending_list(),
            "policy": self.policy,
            "share": self.share_info(teacher),
            "server_time": self.clock(),
        }
        if teacher:
            msg["me"] = {"id": teacher.id, "name": teacher.name, "via": teacher.via}
        return msg

    def broadcast_state(self) -> None:
        for t in self.teachers:
            t.peer.send_json(self.state_message(t.teacher))

    def broadcast_teachers(self, msg: dict) -> None:
        for t in self.teachers:
            t.peer.send_json(msg)

    async def add_event(self, kind: str, text: str, device_id: int | None = None) -> dict:
        """Panel lentasi uchun voqea. Matnda emoji yo'q — panel turiga qarab SVG ikon qo'yadi (Telegram'da emoji qoladi)."""
        ts = self.clock()
        event_id = await self.db.add_event(kind, text, device_id, ts)
        item = {"id": event_id, "ts": ts, "device_id": device_id, "kind": kind, "text": text}
        self.broadcast_teachers({"type": "event", "item": item})
        return item

    # ------------------------------------------------------------------ qurilmalar
    async def enroll(self, name: str, token_hash: str, platform: str, approved: bool = True) -> int:
        """approved=False — qurilma ustoz tasdig'ini kutadi (Telegram + panel "Kutilayotganlar")."""
        name = normalize_name(name)
        now = self.clock()
        status = STATUS_APPROVED if approved else STATUS_PENDING
        device_id = await self.db.add_device(name, token_hash, platform, status, created_at=now)
        if approved:
            self.devices[device_id] = DeviceInfo(name, platform, now)
            self._join_if_all(device_id)
            self.broadcast_state()
            await self.add_event("enroll", f"Yangi qurilma ro'yxatdan o'tdi: {name}", device_id)
            return device_id
        self.pending[device_id] = DeviceInfo(name, platform, now)
        self.broadcast_state()
        await self.add_event("pending", f"{name} ulanmoqchi ({self.hm(now)})", device_id)
        request = getattr(self.notifier, "enroll_request", None)
        if request:
            self.alerts.spawn(request(device_id, name, platform, self.hm(now)))
        return device_id

    def pending_full(self) -> bool:
        return len(self.pending) >= MAX_PENDING

    async def approve_device(self, device_id) -> str | None:
        """Ustoz qabul qildi. Xato bo'lsa matn qaytaradi."""
        info = self.pending.get(device_id) if isinstance(device_id, int) else None
        if info is None:
            return "So'rov topilmadi (allaqachon ko'rib chiqilgan bo'lishi mumkin)"
        await self.db.set_status(device_id, STATUS_APPROVED)
        self.pending.pop(device_id, None)
        self.devices[device_id] = info
        self._join_if_all(device_id)
        s = self.waiting.pop(device_id, None)
        if s:
            s.approved = True
            self.agents[device_id] = s
            if self.in_lesson(device_id):
                self.seen_in_lesson.add(device_id)
            s.mode = self.desired_mode(device_id)
            s.peer.send_json({"type": "approved", **self.welcome_payload(device_id)})
            self._share_to_new_agent(s)
        self.broadcast_state()
        await self.add_event("enroll", f"{info.name} qabul qilindi", device_id)
        return None

    def _join_if_all(self, device_id: int) -> None:
        """Dars "hammasi bilan" boshlangan bo'lsa, dars paytida qabul qilingan qurilma ham darsga kiradi."""
        if self.lesson_active and self.lesson_all:
            self.members.add(device_id)
            self._save_live()

    async def reject_device(self, device_id) -> str | None:
        info = self.pending.get(device_id) if isinstance(device_id, int) else None
        if info is None:
            return "So'rov topilmadi (allaqachon ko'rib chiqilgan bo'lishi mumkin)"
        await self.db.delete_device(device_id)  # token darhol yaroqsiz
        self.pending.pop(device_id, None)
        s = self.waiting.pop(device_id, None)
        if s:
            s.peer.close(CLOSE_REJECTED, "rejected")
        self.broadcast_state()
        await self.add_event("revoke", f"{info.name} rad etildi", None)
        return None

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
        if device_id in self.pending:
            return await self.reject_device(device_id) is None
        if not await self.db.delete_device(device_id):
            return False
        name = self.name_of(device_id)
        self.devices.pop(device_id, None)
        if device_id in self.locked or device_id in self.members:
            self.locked.discard(device_id)
            self.members.discard(device_id)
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

    # ------------------------------------------------------------------ guruhlar (sinflar)
    def group_list(self) -> list[dict]:
        counts: dict[int, int] = {}
        for info in self.devices.values():
            if info.group_id is not None:
                counts[info.group_id] = counts.get(info.group_id, 0) + 1
        items = [{"id": gid, "name": name, "count": counts.get(gid, 0)} for gid, name in self.groups.items()]
        return sorted(items, key=lambda g: (g["name"].lower(), g["id"]))

    @staticmethod
    def _group_name(name) -> str:
        return " ".join(str(name or "").split())[:GROUP_NAME_MAX]

    def find_group(self, query: str) -> int | None:
        q = self._group_name(query).lower()
        if not q:
            return None
        exact = [gid for gid, n in self.groups.items() if n.lower() == q]
        if exact:
            return exact[0]
        part = [gid for gid, n in self.groups.items() if q in n.lower()]
        return part[0] if len(part) == 1 else None

    async def create_group(self, name) -> tuple[dict | None, str | None]:
        name = self._group_name(name)
        if not name:
            return None, "Guruh nomi bo'sh"
        if len(self.groups) >= MAX_GROUPS:
            return None, f"Guruhlar soni {MAX_GROUPS} tadan oshmasin"
        gid = await self.db.add_group(name, self.clock())
        if gid is None:
            return None, "Bunday guruh bor"
        self.groups[gid] = name
        self.broadcast_state()
        return {"id": gid, "name": name, "count": 0}, None

    async def rename_group(self, gid: int, name) -> str | None:
        name = self._group_name(name)
        if not name:
            return "Guruh nomi bo'sh"
        if gid not in self.groups:
            return "Guruh topilmadi"
        res = await self.db.rename_group(gid, name)
        if res is None:
            return "Bunday guruh bor"
        self.groups[gid] = name
        self.broadcast_state()
        return None

    async def delete_group(self, gid: int) -> bool:
        if gid not in self.groups or not await self.db.delete_group(gid):
            return False
        del self.groups[gid]
        for info in self.devices.values():
            if info.group_id == gid:
                info.group_id = None
        self.broadcast_state()
        return True

    async def set_group(self, ids: list[int] | None, gid: int | None) -> tuple[int, str | None]:
        """O'quvchilarni guruhga qo'shish (gid=None — guruhdan chiqarish)."""
        if not ids:
            return 0, "Hech kim tanlanmagan"
        if gid is not None and gid not in self.groups:
            return 0, "Guruh topilmadi"
        valid = [d for d in ids if d in self.devices]
        if not valid:
            return 0, "Qurilma topilmadi"
        await self.db.set_device_group(valid, gid)
        for d in valid:
            self.devices[d].group_id = gid
        self.broadcast_state()
        return len(valid), None

    # ------------------------------------------------------------------ agentlar
    async def authenticate_agent(self, device_id, token) -> bool:
        if not isinstance(device_id, int) or not isinstance(token, str):
            return False
        device = await self.db.get_device(device_id)
        return bool(device) and token_matches(token, device.token_hash)

    def agent_connected(self, device_id: int, peer: Peer, platform: str = "windows", ip: str = "?") -> AgentSession:
        if device_id in self.pending:
            return self._waiting_connected(device_id, peer, platform, ip)
        old = self.agents.get(device_id)
        if old:
            old.peer.close(CLOSE_REPLACED, "replaced")
        s = AgentSession(device_id, peer, platform, ip, last_seen=self.clock())
        self.agents[device_id] = s
        info = self.devices.setdefault(device_id, DeviceInfo(f"#{device_id}", platform))
        info.platform = platform
        self.offline_since.pop(device_id, None)
        if self.in_lesson(device_id):
            self.seen_in_lesson.add(device_id)
        s.mode = self.desired_mode(device_id)
        peer.send_json({"type": "welcome", **self.welcome_payload(device_id)})
        self._share_to_new_agent(s)
        self.broadcast_state()
        if device_id in self.offline_notified:
            self.offline_notified.discard(device_id)
            self.alerts.spawn(self.add_event("online", f"{info.name}: qayta ulandi ({self.hm()})", device_id))
        return s

    def _waiting_connected(self, device_id: int, peer: Peer, platform: str, ip: str) -> AgentSession:
        """Tasdiqlanmagan qurilma: faqat "kutilmoqda" xabari, dars/rejim/lock/policy yuborilmaydi."""
        old = self.waiting.get(device_id)
        if old:
            old.peer.close(CLOSE_REPLACED, "replaced")
        s = AgentSession(device_id, peer, platform, ip, last_seen=self.clock(), approved=False)
        self.waiting[device_id] = s
        peer.send_json({"type": "welcome", "device_id": device_id, "name": self.pending[device_id].name,
                        "pending": True, "lesson": {"active": False, "remaining_s": None},
                        "locked": False, "mode": MODE_IDLE})
        self.broadcast_state()
        return s

    def agent_disconnected(self, s: AgentSession, at: float | None = None) -> None:
        if not s.approved:
            if self.waiting.get(s.device_id) is s:
                del self.waiting[s.device_id]
                self.broadcast_state()
            return
        if self.agents.get(s.device_id) is not s:
            return  # allaqachon almashtirilgan yoki o'chirilgan
        del self.agents[s.device_id]
        if self.share:
            self.share.showing.discard(s.device_id)
        if self.in_lesson(s.device_id):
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
        elif not s.approved:
            return  # tasdiqlanmagan agentdan faqat heartbeat
        elif kind == "status":
            s.reported_locked = bool(msg.get("locked"))
        elif kind == "share_status":
            self._share_status(s.device_id, bool(msg.get("showing")), bool(msg.get("shown")))
        elif kind == "alert":
            if self.in_lesson(s.device_id):  # dars tashqarisida / darsda bo'lmagandan alert qabul qilinmaydi
                await self.handle_agent_alert(s, msg)

    def agent_frame(self, s: AgentSession, data: bytes) -> str:
        """Kadrni ustozlarga uzatadi. Natija: ok / too_big / no_lesson / bad / rate."""
        s.last_seen = self.clock()
        if len(data) > MAX_FRAME_BYTES:
            return "too_big"
        if not s.approved:
            return "pending"
        if not self.lesson_active:
            return "no_lesson"
        if s.device_id not in self.members:
            return "not_member"  # darsda emas — ekrani hech kimga ko'rsatilmaydi
        hdr = unpack_header(data)
        if hdr is None or hdr.kind == KIND_SHARE:  # agent ustoz ekrani kadrini yubora olmaydi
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
        self.last_alert[s.device_id] = {"ts": self.clock(),
                                        "label": pretty_label(match) if kind == "blocked" else (process or title)[:40]}
        self.broadcast_state()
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

    def close_teacher_sessions(self, sid_hash: str) -> None:
        """Brauzerdan chiqildi — shu sessiya bilan ochilgan panel ulanishlari yopiladi."""
        for t in list(self.teachers):
            if t.teacher.sid_hash == sid_hash:
                t.peer.send_json({"type": "error", "message": "Sessiya tugadi", "fatal": True, "reason": "logout"})
                t.peer.close(CLOSE_AUTH, "logout")
                self.teacher_disconnected(t)

    def teacher_disconnected(self, ts: TeacherSession) -> None:
        if ts in self.teachers:
            self.teachers.remove(ts)
            if self.share and self.share.owner is ts:  # ustoz brauzeri uzildi — ulashish darhol tugaydi
                self.stop_share("teacher_left")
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
            err = await self._lesson_start_cmd(ts, msg)
        elif kind in ("lesson_add", "lesson_remove"):
            ids = parse_ids(msg)
            fn = self.add_members if kind == "lesson_add" else self.remove_members
            count, err = await fn(ids or [])
            if not err:
                self._done(ts, f"{count} ta o'quvchi " + ("darsga qo'shildi" if kind == "lesson_add" else "darsdan chiqarildi"))
        elif kind == "lesson_stop":
            if not await self.stop_lesson("teacher"):
                err = "Dars boshlanmagan"
        elif kind in ("lock", "unlock"):
            ids = parse_ids(msg)
            count, err = self.set_locked_many(ids or [], kind == "lock")
            if not err:
                who = self.name_of(ids[0]) if count == 1 and ids and len(ids) == 1 else f"{count} ta notebook"
                self._done(ts, f"{who} " + ("bloklandi" if kind == "lock" else "ochildi"))
        elif kind in ("lock_all", "unlock_all"):
            if msg.get("confirm") is not True:  # xavfli amal: panel tasdiq so'ragandan keyingina
                err = "Tasdiq kerak"
            else:
                count, err = self.set_locked_all(kind == "lock_all")
                if not err:
                    self._done(ts, f"Hammasi {'bloklandi' if kind == 'lock_all' else 'ochildi'} ({count} ta)")
        elif kind == "approve":
            err = await self.approve_device(msg.get("device_id"))
        elif kind == "reject":
            err = await self.reject_device(msg.get("device_id"))
        elif kind == "view":
            did = msg.get("device_id")
            ts.viewing = did if isinstance(did, int) and did in self.devices else None
            self.recompute_modes()
        elif kind == "share_start":
            err = self.start_share(ts, msg.get("targets"), bool(msg.get("thumbs")))
        elif kind == "share_stop":
            if self.share and self.share.owner is ts:
                self.stop_share("teacher")
        elif kind == "share_thumbs":
            err = self.set_share_thumbs(ts, bool(msg.get("on")))
        if err:
            ts.peer.send_json({"type": "error", "message": err})

    async def _lesson_start_cmd(self, ts: TeacherSession, msg: dict) -> str | None:
        """members: "all" (yoki yo'q) | [device_id] ; group_id: shu guruh (members yo'q bo'lsa — guruh a'zolari)."""
        if self.lesson_active:
            return "Dars allaqachon boshlangan"
        gid = msg.get("group_id")
        title = None
        if gid is not None:
            if not isinstance(gid, int) or gid not in self.groups:
                return "Guruh topilmadi"
            title = self.groups[gid]
        raw = msg.get("members")
        if raw is None and gid is not None:
            members = [d for d, i in self.devices.items() if i.group_id == gid]
        elif raw in (None, "all"):
            members = None
        else:
            members = parse_ids({"device_ids": raw})
            if members is None:
                return "Hech kim tanlanmagan"
        if members is not None and not any(d in self.devices for d in members):
            return "Hech kim tanlanmagan" if gid is None else "Guruhda o'quvchi yo'q"
        await self.start_lesson(ts.teacher.name, members, title)
        return None

    @staticmethod
    def _done(ts: TeacherSession, message: str) -> None:
        """Amal bajarildi — panelda qisqa xabar (toast)."""
        ts.peer.send_json({"type": "done", "message": message})

    # ------------------------------------------------------------------ dars va bloklash
    async def start_lesson(self, by: str = "", members: list[int] | None = None, title: str | None = None) -> bool:
        """members=None — hamma tasdiqlangan qurilma. Darsga kirmaganlarga hech narsa yuborilmaydi."""
        if self.lesson_active:
            return False
        now = self.clock()
        self.lesson_started = now
        self.lesson_ends = now + self.settings.lesson_max_minutes * 60
        self.members = set(self.devices) if members is None else {d for d in members if d in self.devices}
        self.lesson_title = title
        self.lesson_all = members is None
        self.locked.clear()
        self.thumbs.clear()
        self.last_alert.clear()
        self.offline_since.clear()
        self.offline_notified.clear()
        self.seen_in_lesson = self.members & set(self.agents)
        self.alerts.reset()
        for did in self.members & set(self.agents):
            self.agents[did].peer.send_json({"type": "lesson", **self.lesson_for_agent(did)})
        self.recompute_modes()
        self.broadcast_state()
        self._save_live()
        who = f"{title}, " if title else ""
        await self.add_event("lesson", f"Dars boshlandi ({self.hm(now)}, {who}{len(self.members)} o'quvchi)"
                             + (f" — {by}" if by else ""))
        return True

    async def add_members(self, ids: list[int]) -> tuple[int, str | None]:
        """Dars davomida o'quvchini qo'shish: dars xabari, rejim, (ulashish bo'lsa) ustoz ekrani."""
        if not self.lesson_active:
            return 0, "Dars boshlanmagan"
        if not ids:
            return 0, "Hech kim tanlanmagan"
        new = [d for d in ids if d in self.devices and d not in self.members]
        if not new:
            return 0, "Tanlanganlar allaqachon darsda"
        self.members.update(new)
        for did in new:
            s = self.agents.get(did)
            if s:
                self.seen_in_lesson.add(did)
                s.peer.send_json({"type": "lesson", **self.lesson_for_agent(did)})
                self._share_to_new_agent(s)
        self.recompute_modes()
        self.broadcast_state()
        self._save_live()
        await self.add_event("lesson", self._names_text(new) + " darsga qo'shildi")
        return len(new), None

    async def remove_members(self, ids: list[int]) -> tuple[int, str | None]:
        """Darsdan chiqarish: agent darhol jim (belgi yo'qoladi, ochiladi, ekran olinmaydi)."""
        if not self.lesson_active:
            return 0, "Dars boshlanmagan"
        if not ids:
            return 0, "Hech kim tanlanmagan"
        gone = [d for d in ids if d in self.members]
        if not gone:
            return 0, "Tanlanganlar darsda emas"
        for did in gone:
            self.members.discard(did)
            self.locked.discard(did)
            self.thumbs.pop(did, None)
            self.last_alert.pop(did, None)
            self.offline_since.pop(did, None)
            self.seen_in_lesson.discard(did)
            self.offline_notified.discard(did)
            for t in self.teachers:
                if t.viewing == did:
                    t.viewing = None
            if self.share:
                self.share.showing.discard(did)
                if self.share.targets is not None:
                    self.share.targets.discard(did)
            s = self.agents.get(did)
            if s:  # agent "dars tugadi" deb biladi: ochiladi, ulashish oynasi yopiladi, kadr yubormaydi
                s.mode = MODE_IDLE
                s.peer.send_json({"type": "lesson", "active": False, "remaining_s": None})
                s.peer.send_json({"type": "mode", "mode": MODE_IDLE})
        if self.share and self.share.targets is not None and not self.share.targets:
            self.stop_share("teacher")  # tanlanganlarning hammasi chiqdi
        self.broadcast_teachers({"type": "frames_clear", "device_ids": gone})
        self.recompute_modes()
        self.broadcast_state()
        self._save_live()
        await self.add_event("lesson", self._names_text(gone) + " darsdan chiqarildi")
        return len(gone), None

    def _names_text(self, ids: list[int]) -> str:
        names = [self.name_of(d) for d in ids]
        return ", ".join(names) if len(names) <= 3 else f"{', '.join(names[:3])} va yana {len(names) - 3} ta"

    async def stop_lesson(self, reason: str = "teacher") -> bool:
        if not self.lesson_active:
            return False
        self.stop_share("lesson_end")
        members = self.members
        self.lesson_started = self.lesson_ends = None
        self.members = set()
        self.lesson_title = None
        self.lesson_all = False
        unlocked = len(self.locked)
        self.locked.clear()
        self.thumbs.clear()  # dars tugadi — xotiradagi kadrlar o'chiriladi
        self.last_alert.clear()
        self.offline_since.clear()
        self.offline_notified.clear()
        self.seen_in_lesson.clear()
        self.alerts.reset()
        for t in self.teachers:
            t.viewing = None
        for did, s in self.agents.items():
            s.mode = MODE_IDLE
            if did not in members:
                continue  # darsda bo'lmaganlar umuman bezovta qilinmaydi
            s.peer.send_json({"type": "lesson", "active": False, "remaining_s": None})
            s.peer.send_json({"type": "lock", "locked": False})
            s.peer.send_json({"type": "mode", "mode": MODE_IDLE})
        self.broadcast_teachers({"type": "frames_clear"})
        self.broadcast_state()
        self._save_live()
        if reason == "auto":
            text = (f"Dars avtomatik tugatildi ({self.settings.lesson_max_minutes} daqiqa o'tdi). "
                    "Barcha qurilmalar ochildi.")
            self.alerts.spawn(self.notifier.info("⏰ " + text))  # Telegram'da emoji, panel lentasida SVG ikon
        else:
            text = f"Dars tugadi ({self.hm()})" + (f", {unlocked} ta qurilma ochildi" if unlocked else "")
        await self.add_event("lesson", text)
        return True

    def set_locked(self, device_id, locked: bool) -> str | None:
        """Bitta qurilma. Xato bo'lsa matn qaytaradi."""
        if not isinstance(device_id, int) or isinstance(device_id, bool):
            return "Qurilma topilmadi" if self.lesson_active else "Dars boshlanmagan"
        return self.set_locked_many([device_id], locked)[1]

    def set_locked_many(self, ids: list[int], locked: bool) -> tuple[int, str | None]:
        """Faqat ro'yxatdagi qurilmalar. Bo'sh ro'yxat — hech narsa qilinmaydi (xato)."""
        if not self.lesson_active:
            return 0, "Dars boshlanmagan"
        if not ids:
            return 0, "Hech kim tanlanmagan"
        known = [d for d in ids if d in self.devices]
        if not known:
            return 0, "Qurilma topilmadi"
        valid = [d for d in known if d in self.members]  # darsda bo'lmagan notebook bloklanmaydi
        if not valid:
            return 0, "O'quvchi darsda emas" if len(known) == 1 else "Tanlanganlar darsda emas"
        for did in valid:
            if locked:
                self.locked.add(did)
            else:
                self.locked.discard(did)
            s = self.agents.get(did)
            if s:
                s.peer.send_json({"type": "lock", "locked": locked})
        self.broadcast_state()
        self._save_live()
        return len(valid), None

    def set_locked_all(self, locked: bool) -> tuple[int, str | None]:
        """Hammasi (panel tasdiq so'raydi, bot — alohida buyruq)."""
        if not self.lesson_active:
            return 0, "Dars boshlanmagan"
        if not self.members:
            return 0, None
        return self.set_locked_many(sorted(self.members), locked)

    # ------------------------------------------------------------------ ustoz ekranini ulashish
    def share_targets(self, device_id: int) -> bool:
        sh = self.share
        return bool(sh) and device_id in self.members and (sh.targets is None or device_id in sh.targets)

    def share_target_ids(self) -> list[int]:
        """Hozir ulashishni olishi kerak bo'lgan online (tasdiqlangan) agentlar."""
        return [did for did in self.agents if self.share_targets(did)]

    def share_info(self, teacher: Teacher | None = None) -> dict:
        sh = self.share
        if not sh:
            return {"active": False}
        online = self.share_target_ids()
        lat = sorted(sh.first_ms.values())
        return {
            "active": True, "mine": bool(teacher) and sh.owner.teacher is teacher,
            "owner": sh.owner.teacher.name, "targets": "all" if sh.targets is None else sorted(sh.targets),
            "thumbs": sh.thumbs, "started_at": sh.started_at,
            "online": len(online), "viewers": len(sh.showing.intersection(online)),
            "target_ids": sorted(online), "viewer_ids": sorted(sh.showing.intersection(online)),
            "shown": len(set(sh.first_ms).intersection(online)),  # 1-kadr haqiqatan ekranda ko'ringan
            # birinchi kadr kechikishi: server buyruq olgan/agent qo'shilgan paytdan o'quvchi ekranida ko'ringuncha
            "latency_ms": lat[len(lat) // 2] if lat else None, "latency_max_ms": lat[-1] if lat else None,
        }

    def _share_to_new_agent(self, s: AgentSession) -> None:
        if self.share and self.share_targets(s.device_id):
            self.share.sent_at[s.device_id] = self.clock()
            self.share.first_ms.pop(s.device_id, None)
            s.peer.send_json({"type": "share", "active": True})
            if self.share.frame:
                s.peer.send_share(self.share.frame)

    def start_share(self, ts: TeacherSession, targets, thumbs: bool = False) -> str | None:
        """targets: "all" yoki device_id ro'yxati. Ulashish davom etayotganda qayta chaqirilsa — maqsadlar yangilanadi."""
        if not self.lesson_active:
            return "Avval darsni boshlang"
        if self.share and self.share.owner is not ts:
            return f"{self.share.owner.teacher.name} ekranini ulashmoqda"
        if targets == "all":  # aniq "all" kerak: maqsadsiz buyruq hech kimga ko'rsatmaydi
            new_targets = None
        elif isinstance(targets, list) and all(isinstance(x, int) for x in targets):
            new_targets = {x for x in targets if x in self.members}
            if not new_targets:
                return "Tanlanganlar darsda emas" if any(x in self.devices for x in targets) else "Hech kim tanlanmagan"
        else:
            return "Noto'g'ri ro'yxat"
        before = set(self.share_target_ids()) if self.share else set()
        if self.share is None:
            self.share = ShareState(ts, new_targets, started_at=self.clock(), thumbs=thumbs)
            who = "hammaga" if new_targets is None else f"{len(new_targets)} ta o'quvchiga"
            self.alerts.spawn(self.add_event("share", f"{ts.teacher.name} ekranini ulashmoqda ({who})"))
        else:
            self.share.targets, self.share.thumbs = new_targets, thumbs
        after = set(self.share_target_ids())
        for did in after - before:
            self._share_to_new_agent(self.agents[did])
        for did in before - after:
            self.agents[did].peer.send_json({"type": "share", "active": False})
            self.share.showing.discard(did)
        self.recompute_modes()
        self.broadcast_state()
        return None

    def stop_share(self, reason: str = "teacher") -> bool:
        """reason: teacher | teacher_left | lesson_end | bot. Hamma agentda oyna darhol yopiladi."""
        sh = self.share
        if sh is None:
            return False
        targets = [did for did in self.agents if did in self.members and (sh.targets is None or did in sh.targets)]
        self.share = None  # avval holat: recompute_modes thumb ga qaytarsin
        for did in targets:  # darsda bo'lmaganlar bezovta qilinmaydi
            self.agents[did].peer.send_json({"type": "share", "active": False})
        self.recompute_modes()
        self.broadcast_state()
        mins = max(1, round((self.clock() - sh.started_at) / 60))
        why = {"teacher_left": " (ustoz brauzeri uzildi)", "lesson_end": " (dars tugadi)",
               "bot": " (bot orqali to'xtatildi)"}.get(reason, "")
        self.alerts.spawn(self.add_event("share", f"Ekran ulashish tugadi — {mins} daq.{why}"))
        return True

    def set_share_thumbs(self, ts: TeacherSession, on: bool) -> str | None:
        if not self.share or self.share.owner is not ts:
            return "Ulashish yo'q"
        self.share.thumbs = on
        self.recompute_modes()
        self.broadcast_state()
        return None

    def teacher_frame(self, ts: TeacherSession, data: bytes) -> str:
        """Ustoz brauzeridan kelgan ekran kadri → maqsad agentlarga (diskka yozilmaydi)."""
        ts.last_seen = self.clock()
        sh = self.share
        if not sh or sh.owner is not ts or not self.lesson_active:
            return "no_share"
        if len(data) > MAX_SHARE_BYTES:
            return "too_big"
        hdr = unpack_header(data)
        if hdr is None or hdr.kind != KIND_SHARE:
            return "bad"
        if not sh.bucket.allow():
            return "rate"
        sh.frame = data if hdr.device_id == 0 else restamp(data, 0)
        sh.frames += 1
        sh.bytes_in += len(data)
        for did in self.share_target_ids():
            self.agents[did].peer.send_share(sh.frame)
        return "ok"

    def _share_status(self, device_id: int, showing: bool, shown: bool = False) -> None:
        sh = self.share
        if not sh:
            return
        before = (len(sh.showing), len(sh.first_ms))
        if showing and self.share_targets(device_id):
            sh.showing.add(device_id)
            if shown and device_id in sh.sent_at and device_id not in sh.first_ms:
                sh.first_ms[device_id] = max(0, round((self.clock() - sh.sent_at[device_id]) * 1000))
                log.info("ulashish: %s da 1-kadr %d ms", self.name_of(device_id), sh.first_ms[device_id])
        else:
            sh.showing.discard(device_id)
        if (len(sh.showing), len(sh.first_ms)) != before:
            self.broadcast_state()

    # ------------------------------------------------------------------ davriy tekshiruv
    async def tick(self) -> None:
        now = self.clock()
        # 1) heartbeat yo'q agentlar → offline
        for s in list(self.agents.values()):
            if now - s.last_seen > OFFLINE_AFTER_S:
                log.info("agent %s heartbeat timeout", s.device_id)
                s.peer.close(CLOSE_TIMEOUT, "heartbeat timeout")
                self.agent_disconnected(s, at=s.last_seen)
        for s in list(self.waiting.values()):
            if now - s.last_seen > OFFLINE_AFTER_S:
                s.peer.close(CLOSE_TIMEOUT, "heartbeat timeout")
                self.agent_disconnected(s)
        if now >= self._next_cleanup:  # 24 soatdan eski tasdiqlanmagan so'rovlar
            self._next_cleanup = now + 600
            for did in await self.db.delete_pending_before(now - PENDING_TTL_S):
                self.pending.pop(did, None)
                s = self.waiting.pop(did, None)
                if s:
                    s.peer.close(CLOSE_REJECTED, "expired")
                self.broadcast_state()
        # 2) javobsiz ustoz ulanishlari
        for t in list(self.teachers):
            if now - t.last_seen > TEACHER_TIMEOUT_S:
                t.peer.close(CLOSE_TIMEOUT, "timeout")
                self.teacher_disconnected(t)
        # 3) dars vaqtida 30 s dan ko'p offline → Telegram
        if self.lesson_active:
            for did, since in list(self.offline_since.items()):
                if (did in self.seen_in_lesson and did not in self.offline_notified
                        and did in self.members and now - since > OFFLINE_AFTER_S):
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
        for s in list(self.agents.values()) + list(self.waiting.values()):
            s.peer.close(1001, "server shutdown")
        for t in list(self.teachers):
            t.peer.close(1001, "server shutdown")
        await self.alerts.drain()
