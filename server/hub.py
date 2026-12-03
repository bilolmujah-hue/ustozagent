"""Hub — serverning xotiradagi jonli holati va barcha biznes-mantiq.

Rollar (v2.0):
* **Bosh admin** — env `TEACHER_IDS`. Hamma ustoz/sinf/qurilmani boshqaradi (admin paneli, REST).
* **Ustoz** — `teachers` jadvali (admin qo'shadi). Faqat o'z sinflarini ko'radi va boshqaradi.
* **Sinf** — egasi bor (`owner`, None — admin sinfi), o'z ulanish kodi bor. Qurilma bitta sinfda.

Jonli holat **xonalar** (`Room`) bo'yicha: har ustozning o'z xonasi (dars, a'zolar, bloklash, ekran ulashish,
panel ulanishlari, policy). Admin sinflari (egasiz va "Default") — umumiy `ADMIN_ROOM` (0) xonada, uni barcha
bosh adminlar ko'radi. Qurilmaning xonasi uning sinfi egasidan kelib chiqadi; hamma buyruq, kadr, voqea va alert
shu xona chegarasidan chiqmaydi — bir ustoz boshqasining o'quvchisini ko'ra ham, boshqara ham olmaydi.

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
from .auth import DEV_TEACHER_ID, ROLE_ADMIN, ROLE_TEACHER, Teacher, token_matches
from .config import Settings
from .db import (
    DEFAULT_POLICY, STATUS_APPROVED, STATUS_PENDING, TEACHER_ACTIVE, TEACHER_BLOCKED, Database, normalize_code,
)
from .peers import Peer
from .ratelimit import TokenBucket

log = logging.getLogger(__name__)

ADMIN_ROOM = 0                   # bosh adminlarning umumiy xonasi (egasiz sinflar, "Default")
TEACHER_TIMEOUT_S = 60.0
MAX_RATE_VIOLATIONS = 200
POLICY_MAX_ITEMS = 200
POLICY_ITEM_MAX_LEN = 64
MAX_PENDING = 40                 # bir vaqtda kutilayotgan so'rovlar (spamdan himoya)
MAX_IDS = 200                    # bitta buyruqdagi device_ids chegarasi
MAX_GROUPS = 50                  # bitta ustozdagi sinflar
MAX_TEACHERS = 200
GROUP_NAME_MAX = 32
PENDING_TTL_S = 24 * 3600        # tasdiqlanmagan so'rov 24 soatdan keyin o'chiriladi
SHARE_RESEND_AFTER_S = 1.5       # 1-kadr ko'ringani tasdiqlanmasa — oxirgi kadr qayta yuboriladi
SHARE_RESEND_MAX = 3             # (v1.2.0 agent oyna ochilmasdan kelgan kadrni tashlab yuborardi)


@dataclass
class DeviceInfo:
    name: str
    platform: str = "windows"
    created_at: float = 0.0
    group_id: int | None = None      # sinf (classes.id); tasdiqlangan qurilmada doim bor


@dataclass
class ClassInfo:
    id: int
    name: str
    owner: int | None                # ustoz Telegram ID; None — bosh admin sinfi
    code: str                        # ulanish kodi
    is_default: bool = False
    created_at: float = 0.0


@dataclass
class StaffInfo:
    """Admin qo'shgan ustoz."""
    id: int
    name: str
    status: str = TEACHER_ACTIVE
    created_at: float = 0.0
    added_by: int | None = None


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
    room: int = ADMIN_ROOM
    bucket: TokenBucket = field(default_factory=lambda: TokenBucket(20, 40))


@dataclass(eq=False)
class ShareState:
    """Ustoz ekranini ulashish (xonada bitta vaqtda bitta ustoz). Kadr faqat xotirada, ulashish tugasa o'chiriladi."""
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
    resent: dict[int, int] = field(default_factory=dict)      # tasdiqlanmagan agentlarga qayta yuborishlar soni
    bucket: TokenBucket = field(default_factory=lambda: TokenBucket(8, 16))


@dataclass(eq=False)
class Room:
    """Bitta ustozning (yoki adminlarning) jonli holati."""
    key: int
    policy: dict
    teachers: list[TeacherSession] = field(default_factory=list)
    lesson_started: float | None = None
    lesson_ends: float | None = None
    members: set[int] = field(default_factory=set)   # faqat shular darsda
    locked: set[int] = field(default_factory=set)
    lesson_title: str | None = None
    lesson_all: bool = False                         # "hammasi" bilan — yangi qabul qilinganlar ham qo'shiladi
    share: ShareState | None = None

    @property
    def lesson_active(self) -> bool:
        return self.lesson_started is not None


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


def policy_key(room_key: int) -> str:
    return "policy" if room_key == ADMIN_ROOM else f"policy:{room_key}"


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
        self.classes: dict[int, ClassInfo] = {}
        self.default_class: int | None = None
        self.staff: dict[int, StaffInfo] = {}              # admin qo'shgan ustozlar
        self.names: dict[int, str] = {}                    # adminlarning oxirgi ma'lum ismi (statistika uchun)
        self.rooms: dict[int, Room] = {}
        self._policies: dict[int, dict] = {}
        self._next_cleanup = 0.0
        # qurilma bo'yicha (qurilma bir vaqtda faqat bitta xonada bo'ladi)
        self.thumbs: dict[int, bytes] = {}
        self.offline_since: dict[int, float] = {}
        self.seen_in_lesson: set[int] = set()
        self.offline_notified: set[int] = set()
        self.last_alert: dict[int, dict] = {}    # device_id → {ts, label} (panel kartasida "taqiqlangan ilova")
        self.activity: dict[int, dict] = {}      # device_id → {app, title, windows} — faqat dars davomida, xotirada
        self.room(ADMIN_ROOM)

    async def load(self) -> None:
        for c in await self.db.list_classes():
            self.classes[c["id"]] = ClassInfo(c["id"], c["name"], c["teacher_id"], c["code"],
                                              bool(c["is_default"]), c["created_at"])
            if c["is_default"]:
                self.default_class = c["id"]
        for t in await self.db.list_teachers():
            self.staff[t["id"]] = StaffInfo(t["id"], t["name"], t["status"], t["created_at"], t["added_by"])
        for d in await self.db.list_devices():
            if d.status == STATUS_APPROVED:
                cid = d.class_id if d.class_id in self.classes else self.default_class
                self.devices[d.id] = DeviceInfo(d.name, d.platform, d.created_at, cid)
            else:
                self.pending[d.id] = DeviceInfo(d.name, d.platform, d.created_at, None)
        self._policies[ADMIN_ROOM] = normalize_policy(await self.db.get_setting("policy", DEFAULT_POLICY))
        for tid in self.staff:
            saved = await self.db.get_setting(policy_key(tid), None)
            if saved is not None:
                self._policies[tid] = normalize_policy(saved)
        for room in self.rooms.values():
            room.policy = self._policy_for(room.key)
        await self._restore_live()

    # ------------------------------------------------------------------ rollar va xonalar
    def role_of(self, uid) -> str | None:
        """admin — env TEACHER_IDS; teacher — bazadagi faol ustoz; None — ruxsat yo'q."""
        if not isinstance(uid, int):
            return None
        if uid in self.settings.teacher_ids:
            return ROLE_ADMIN
        s = self.staff.get(uid)
        return ROLE_TEACHER if s and s.status == TEACHER_ACTIVE else None

    def teacher_role(self, teacher: Teacher) -> str | None:
        if teacher.via == "dev" and teacher.id == DEV_TEACHER_ID:
            return ROLE_ADMIN if self.settings.bypass_allowed else None
        return self.role_of(teacher.id)

    def room_key_for(self, teacher: Teacher) -> int:
        return ADMIN_ROOM if self.teacher_role(teacher) == ROLE_ADMIN else teacher.id

    def class_room_key(self, cid: int | None) -> int:
        c = self.classes.get(cid) if cid is not None else None
        if c is None or c.owner is None or c.owner in self.settings.teacher_ids or c.owner not in self.staff:
            return ADMIN_ROOM
        return c.owner

    def device_room_key(self, device_id: int) -> int:
        info = self.devices.get(device_id)
        return self.class_room_key(info.group_id) if info else ADMIN_ROOM

    def _policy_for(self, key: int) -> dict:
        p = self._policies.get(key) or self._policies.get(ADMIN_ROOM) or normalize_policy(DEFAULT_POLICY)
        return dict(p)

    def room(self, key: int) -> Room:
        r = self.rooms.get(key)
        if r is None:
            r = self.rooms[key] = Room(key, self._policy_for(key))
        return r

    def room_of(self, device_id: int) -> Room:
        return self.room(self.device_room_key(device_id))

    def room_devices(self, key: int) -> list[int]:
        return [d for d in self.devices if self.device_room_key(d) == key]

    def room_classes(self, key: int) -> list[int]:
        return [c for c in self.classes if self.class_room_key(c) == key]

    def recipients(self, key: int) -> list[int] | None:
        """Telegram xabarlari kimga: ustoz xonasi — o'sha ustoz; admin xonasi — None (bosh adminlar)."""
        return None if key == ADMIN_ROOM else [key]

    def can_device(self, teacher: Teacher, device_id) -> bool:
        """REST boshqaruv: admin — hamma qurilma; ustoz — faqat o'z sinflaridagi."""
        if device_id in self.pending:
            return self.teacher_role(teacher) == ROLE_ADMIN
        if device_id not in self.devices:
            return False
        return self.teacher_role(teacher) == ROLE_ADMIN or self.device_room_key(device_id) == teacher.id

    def can_class(self, teacher: Teacher, cid) -> bool:
        if cid not in self.classes:
            return False
        return self.teacher_role(teacher) == ROLE_ADMIN or self.class_room_key(cid) == teacher.id

    # --- eski API (bitta global dars) bilan moslik: admin xonasi ---
    @property
    def admin_room(self) -> Room:
        return self.room(ADMIN_ROOM)

    @property
    def lesson_active(self) -> bool:
        return self.admin_room.lesson_active

    @property
    def lesson_started(self) -> float | None:
        return self.admin_room.lesson_started

    @property
    def lesson_ends(self) -> float | None:
        return self.admin_room.lesson_ends

    @lesson_ends.setter
    def lesson_ends(self, value: float | None) -> None:
        self.admin_room.lesson_ends = value

    @property
    def members(self) -> set[int]:
        return self.admin_room.members

    @property
    def locked(self) -> set[int]:
        return self.admin_room.locked

    @property
    def lesson_title(self) -> str | None:
        return self.admin_room.lesson_title

    @property
    def lesson_all(self) -> bool:
        return self.admin_room.lesson_all

    @property
    def share(self) -> ShareState | None:
        return self.admin_room.share

    @property
    def policy(self) -> dict:
        return self.admin_room.policy

    @property
    def teachers(self) -> list[TeacherSession]:
        return [t for r in self.rooms.values() for t in r.teachers]

    @property
    def groups(self) -> dict[int, str]:
        return {cid: c.name for cid, c in self.classes.items()}

    # ------------------------------------------------------------------ dars holatini saqlash
    # Server qayta ishga tushsa (redeploy/crash) darslar va bloklashlar tiklanadi. Kadrlar saqlanmaydi.
    async def _restore_live(self) -> None:
        live = await self.db.get_setting("live", None)
        if not isinstance(live, dict):
            return
        rooms = live.get("rooms")
        if rooms is None and "lesson_started" in live:  # v1.x: bitta global dars → admin xonasi
            rooms = {str(ADMIN_ROOM): live}
        changed = False
        for raw_key, st in (rooms or {}).items():
            try:
                key = int(raw_key)
            except (TypeError, ValueError):
                continue
            if not isinstance(st, dict):
                continue
            started, ends = st.get("lesson_started"), st.get("lesson_ends")
            if not isinstance(started, (int, float)) or not isinstance(ends, (int, float)) or ends <= self.clock():
                changed = True
                continue
            if key != ADMIN_ROOM and self.role_of(key) != ROLE_TEACHER:
                changed = True
                continue  # ustoz o'chirilgan/bloklangan
            r = self.room(key)
            mine = set(self.room_devices(key))
            r.lesson_started, r.lesson_ends = float(started), float(ends)
            saved = st.get("members")  # eski saqlovda yo'q — hamma a'zo
            r.members = mine if saved is None else {d for d in saved if d in mine}
            r.lesson_title = st.get("title") if isinstance(st.get("title"), str) else None
            r.lesson_all = bool(st.get("all", saved is None))
            r.locked = {d for d in st.get("locked") or [] if d in r.members}
            log.info("dars tiklandi (xona %s): %d daqiqa qoldi, %d ta bloklangan",
                     key, int((ends - self.clock()) // 60), len(r.locked))
        if changed:
            self._save_live()

    def _save_live(self) -> None:
        rooms = {str(r.key): {"lesson_started": r.lesson_started, "lesson_ends": r.lesson_ends,
                              "locked": sorted(r.locked), "members": sorted(r.members),
                              "title": r.lesson_title, "all": r.lesson_all}
                 for r in self.rooms.values() if r.lesson_active}
        self.alerts.spawn(self.db.set_setting("live", {"rooms": rooms} if rooms else {}))

    # ------------------------------------------------------------------ yordamchilar
    def hm(self, ts: float | None = None) -> str:
        return datetime.fromtimestamp(self.clock() if ts is None else ts, self.settings.tz).strftime("%H:%M")

    def name_of(self, device_id: int) -> str:
        info = self.devices.get(device_id)
        return info.name if info else f"#{device_id}"

    def teacher_name(self, uid: int | None) -> str:
        if uid is None:
            return "Bosh admin"
        s = self.staff.get(uid)
        return s.name if s else self.names.get(uid, str(uid))

    def in_lesson(self, device_id: int) -> bool:
        """Qurilma o'z xonasidagi darsning a'zosimi. A'zo bo'lmasa — hech narsa olmaydi va yubormaydi."""
        if device_id not in self.devices:
            return False
        r = self.room_of(device_id)
        return r.lesson_active and device_id in r.members

    def lesson_for_agent(self, device_id: int) -> dict:
        if not self.in_lesson(device_id):
            return {"active": False, "remaining_s": None}
        r = self.room_of(device_id)
        return {"active": True, "remaining_s": max(0, int(r.lesson_ends - self.clock()))}

    def desired_mode(self, device_id: int) -> str:
        r = self.room_of(device_id)
        if not self.in_lesson(device_id) or not r.teachers:
            return MODE_IDLE
        if any(t.viewing == device_id for t in r.teachers):
            return MODE_BIG
        if r.share and not r.share.thumbs and self.share_targets(device_id):
            return MODE_IDLE  # ustoz ekranini ko'rmoqda — trafik tejaladi
        return MODE_THUMB

    def recompute_modes(self, key: int | None = None) -> None:
        for s in self.agents.values():
            if key is not None and self.device_room_key(s.device_id) != key:
                continue
            mode = self.desired_mode(s.device_id)
            if mode != s.mode:
                s.mode = mode
                s.peer.send_json({"type": "mode", "mode": mode})

    def device_list(self, key: int = ADMIN_ROOM) -> list[dict]:
        r = self.room(key)
        items = [
            {"id": did, "name": info.name, "platform": info.platform, "group_id": info.group_id,
             "online": did in self.agents, "locked": did in r.locked, "alert": self.last_alert.get(did),
             "in_lesson": r.lesson_active and did in r.members, "activity": self.activity.get(did)}
            for did, info in self.devices.items() if self.class_room_key(info.group_id) == key
        ]
        return sorted(items, key=lambda d: (d["name"].lower(), d["id"]))

    def pending_list(self) -> list[dict]:
        items = [{"id": did, "name": info.name, "platform": info.platform, "created_at": info.created_at,
                  "online": did in self.waiting} for did, info in self.pending.items()]
        return sorted(items, key=lambda d: d["created_at"])

    def welcome_payload(self, device_id: int) -> dict:
        s = self.agents.get(device_id)
        r = self.room_of(device_id)
        return {
            "device_id": device_id, "name": self.name_of(device_id), "pending": False,
            "lesson": self.lesson_for_agent(device_id),
            "locked": self.in_lesson(device_id) and device_id in r.locked,
            "mode": s.mode if s else MODE_IDLE, "policy": r.policy,
        }

    def state_message(self, teacher: Teacher | None = None, key: int = ADMIN_ROOM) -> dict:
        r = self.room(key)
        msg = {
            "type": "state",
            "lesson": {"active": r.lesson_active, "started_at": r.lesson_started,
                       "ends_at": r.lesson_ends, "title": r.lesson_title,
                       "members": len(r.members) if r.lesson_active else 0},
            "devices": self.device_list(key),
            "groups": self.group_list(key),
            "pending": self.pending_list() if key == ADMIN_ROOM else [],
            "policy": r.policy,
            "share": self.share_info(teacher, key),
            "server_time": self.clock(),
        }
        if teacher:
            msg["me"] = {"id": teacher.id, "name": teacher.name, "via": teacher.via,
                         "role": self.teacher_role(teacher)}
        return msg

    def broadcast_state(self, *keys: int) -> None:
        """Kalitsiz — hamma xona."""
        rooms = [self.rooms[k] for k in dict.fromkeys(keys) if k in self.rooms] if keys else list(self.rooms.values())
        for r in rooms:
            for t in r.teachers:
                t.peer.send_json(self.state_message(t.teacher, r.key))

    def broadcast_teachers(self, msg: dict, key: int | None = None) -> None:
        rooms = [self.room(key)] if key is not None else list(self.rooms.values())
        for r in rooms:
            for t in r.teachers:
                t.peer.send_json(msg)

    async def add_event(self, kind: str, text: str, device_id: int | None = None, room: int | None = None) -> dict:
        """Panel lentasi uchun voqea (faqat o'sha xonaning lentasiga). Matnda emoji yo'q — panel SVG ikon qo'yadi."""
        if room is None:
            room = self.device_room_key(device_id) if device_id in self.devices else ADMIN_ROOM
        ts = self.clock()
        event_id = await self.db.add_event(kind, text, device_id, ts, room)
        item = {"id": event_id, "ts": ts, "device_id": device_id, "kind": kind, "text": text}
        self.broadcast_teachers({"type": "event", "item": item}, room)
        return item

    # ------------------------------------------------------------------ qurilmalar
    def class_by_code(self, code: str) -> int | None:
        code = normalize_code(code)
        if not code:
            return None
        for cid, c in self.classes.items():
            if c.code == code:
                return cid
        return None

    async def enroll(self, name: str, token_hash: str, platform: str, approved: bool = True,
                     class_id: int | None = None) -> int:
        """approved=False — qurilma bosh admin tasdig'ini kutadi. approved=True — `class_id` sinfiga
        (ko'rsatilmasa — "Default")."""
        name = normalize_name(name)
        now = self.clock()
        if approved:
            cid = class_id if class_id in self.classes else self.default_class
            device_id = await self.db.add_device(name, token_hash, platform, STATUS_APPROVED, created_at=now,
                                                 class_id=cid)
            self.devices[device_id] = DeviceInfo(name, platform, now, cid)
            key = self.device_room_key(device_id)
            self._join_if_all(device_id)
            self.broadcast_state(key)
            where = f" → {self.classes[cid].name}" if cid in self.classes else ""
            await self.add_event("enroll", f"Yangi qurilma ro'yxatdan o'tdi: {name}{where}", device_id)
            return device_id
        device_id = await self.db.add_device(name, token_hash, platform, STATUS_PENDING, created_at=now)
        self.pending[device_id] = DeviceInfo(name, platform, now)
        self.broadcast_state(ADMIN_ROOM)
        await self.add_event("pending", f"{name} ulanmoqchi ({self.hm(now)})", device_id, room=ADMIN_ROOM)
        request = getattr(self.notifier, "enroll_request", None)
        if request:
            self.alerts.spawn(request(device_id, name, platform, self.hm(now)))
        return device_id

    def pending_full(self) -> bool:
        return len(self.pending) >= MAX_PENDING

    async def approve_device(self, device_id, class_id: int | None = None) -> str | None:
        """Bosh admin qabul qildi (`class_id` sinfiga, yo'q bo'lsa "Default"). Xato bo'lsa matn qaytaradi."""
        info = self.pending.get(device_id) if isinstance(device_id, int) else None
        if info is None:
            return "So'rov topilmadi (allaqachon ko'rib chiqilgan bo'lishi mumkin)"
        cid = class_id if class_id in self.classes else self.default_class
        await self.db.set_status(device_id, STATUS_APPROVED, cid)
        self.pending.pop(device_id, None)
        info.group_id = cid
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
        key = self.device_room_key(device_id)
        self.broadcast_state(ADMIN_ROOM, key)
        await self.add_event("enroll", f"{info.name} qabul qilindi", device_id)
        return None

    def _join_if_all(self, device_id: int) -> None:
        """Dars "hammasi bilan" boshlangan bo'lsa, dars paytida qabul qilingan qurilma ham darsga kiradi."""
        r = self.room_of(device_id)
        if r.lesson_active and r.lesson_all:
            r.members.add(device_id)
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
        self.broadcast_state(ADMIN_ROOM)
        await self.add_event("revoke", f"{info.name} rad etildi", None, room=ADMIN_ROOM)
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
        self.broadcast_state(self.device_room_key(device_id))
        return True

    async def remove_device(self, device_id: int) -> bool:
        """Revoke: qatorni o'chiramiz — token darhol yaroqsiz bo'ladi."""
        if device_id in self.pending:
            return await self.reject_device(device_id) is None
        if device_id not in self.devices:
            return False
        r = self.room_of(device_id)
        if not await self.db.delete_device(device_id):
            return False
        name = self.name_of(device_id)
        self.devices.pop(device_id, None)
        if device_id in r.locked or device_id in r.members:
            r.locked.discard(device_id)
            r.members.discard(device_id)
            self._save_live()
        if r.share:
            r.share.showing.discard(device_id)
        self.thumbs.pop(device_id, None)
        self.activity.pop(device_id, None)
        s = self.agents.pop(device_id, None)
        if s:
            s.peer.close(CLOSE_AUTH, "revoked")
        for t in r.teachers:
            if t.viewing == device_id:
                t.viewing = None
        self.broadcast_state(r.key)
        await self.add_event("revoke", f"Qurilma o'chirildi: {name}", None, room=r.key)
        return True

    async def set_policy(self, raw: dict, key: int = ADMIN_ROOM) -> dict:
        r = self.room(key)
        r.policy = normalize_policy(raw)
        self._policies[key] = r.policy
        await self.db.set_setting(policy_key(key), r.policy)
        for s in self.agents.values():
            if self.device_room_key(s.device_id) == key:
                s.peer.send_json({"type": "policy", **r.policy})
        self.broadcast_state(key)
        return r.policy

    # ------------------------------------------------------------------ sinflar
    def class_dict(self, cid: int) -> dict:
        c = self.classes[cid]
        devs = [d for d, i in self.devices.items() if i.group_id == cid]
        return {"id": cid, "name": c.name, "count": len(devs), "code": c.code, "is_default": c.is_default,
                "teacher_id": c.owner, "online": sum(1 for d in devs if d in self.agents)}

    def group_list(self, key: int | None = ADMIN_ROOM) -> list[dict]:
        """key — shu xonaning sinflari; None — hammasi (admin paneli)."""
        ids = self.classes if key is None else self.room_classes(key)
        items = [self.class_dict(cid) for cid in ids]
        return sorted(items, key=lambda g: (not g["is_default"], g["name"].lower(), g["id"]))

    @staticmethod
    def _group_name(name) -> str:
        return " ".join(str(name or "").split())[:GROUP_NAME_MAX]

    def find_group(self, query: str, key: int = ADMIN_ROOM) -> int | None:
        q = self._group_name(query).lower()
        if not q:
            return None
        mine = {cid: self.classes[cid].name for cid in self.room_classes(key)}
        exact = [gid for gid, n in mine.items() if n.lower() == q]
        if exact:
            return exact[0]
        part = [gid for gid, n in mine.items() if q in n.lower()]
        return part[0] if len(part) == 1 else None

    async def create_group(self, name, owner: int | None = None) -> tuple[dict | None, str | None]:
        """owner — ustoz Telegram ID; None — bosh admin sinfi."""
        name = self._group_name(name)
        if not name:
            return None, "Sinf nomi bo'sh"
        if sum(1 for c in self.classes.values() if c.owner == owner) >= MAX_GROUPS:
            return None, f"Sinflar soni {MAX_GROUPS} tadan oshmasin"
        row = await self.db.add_class(name, owner, self.clock())
        if row is None:
            return None, "Bunday sinf bor"
        self.classes[row["id"]] = ClassInfo(row["id"], name, owner, row["code"], False, row["created_at"])
        self.broadcast_state(self.class_room_key(row["id"]))
        return self.class_dict(row["id"]), None

    async def rename_group(self, gid: int, name) -> str | None:
        name = self._group_name(name)
        if not name:
            return "Sinf nomi bo'sh"
        if gid not in self.classes:
            return "Sinf topilmadi"
        res = await self.db.rename_class(gid, name)
        if res is None:
            return "Bunday sinf bor"
        self.classes[gid].name = name
        self.broadcast_state(self.class_room_key(gid))
        return None

    async def new_class_code(self, gid: int) -> str | None:
        """Kod tarqalib ketsa — yangisi. Eski kod bilan endi ulanib bo'lmaydi (ulangan qurilmalar qoladi)."""
        if gid not in self.classes:
            return None
        code = await self.db.new_class_code(gid)
        if code:
            self.classes[gid].code = code
            self.broadcast_state(self.class_room_key(gid))
        return code

    async def delete_group(self, gid: int) -> bool:
        """"Default" o'chmaydi. Qurilmalari "Default" ga (bosh admin) o'tadi — hech narsa yo'qolmaydi."""
        c = self.classes.get(gid)
        if c is None or c.is_default or self.default_class is None:
            return False
        ids = [d for d, i in self.devices.items() if i.group_id == gid]
        old_key = self.class_room_key(gid)
        if not await self.db.delete_class(gid, self.default_class):
            return False
        for did in ids:
            self._move_one(did, self.default_class)
        del self.classes[gid]
        self.broadcast_state(old_key, ADMIN_ROOM)
        return True

    async def set_group(self, ids: list[int] | None, gid: int | None) -> tuple[int, str | None]:
        """O'quvchilarni boshqa sinfga ko'chirish (gid=None — "Default"). Xona o'zgarsa, eski darsdan chiqadi."""
        if not ids:
            return 0, "Hech kim tanlanmagan"
        if gid is None:
            gid = self.default_class
        if gid not in self.classes:
            return 0, "Sinf topilmadi"
        valid = [d for d in ids if d in self.devices]
        if not valid:
            return 0, "Qurilma topilmadi"
        keys = {self.device_room_key(d) for d in valid} | {self.class_room_key(gid)}
        await self.db.set_device_class(valid, gid)
        for d in valid:
            self._move_one(d, gid)
        self.broadcast_state(*keys)
        return len(valid), None

    async def set_class_owner(self, gid: int, owner: int | None) -> str | None:
        """Bosh admin: sinfni boshqa ustozga (None — o'ziga) biriktiradi. Qurilmalar ham o'tadi."""
        if gid not in self.classes:
            return "Sinf topilmadi"
        if self.classes[gid].is_default and owner is not None:
            return "«Default» sinf bosh adminniki bo'lib qoladi"
        if owner is not None and owner not in self.staff:
            return "Ustoz topilmadi"
        ids = [d for d, i in self.devices.items() if i.group_id == gid]
        old_key = self.class_room_key(gid)
        res = await self.db.set_class_owner(gid, owner)
        if res is None:
            return "Bu ustozda shunday nomli sinf bor"
        old_rooms = {d: old_key for d in ids}
        self.classes[gid].owner = owner
        new_key = self.class_room_key(gid)
        if new_key != old_key:
            for did in ids:
                self._room_changed(did, old_rooms[did], new_key)
        self.broadcast_state(old_key, new_key)
        return None

    def _move_one(self, did: int, gid: int) -> None:
        info = self.devices.get(did)
        if info is None:
            return
        old = self.device_room_key(did)
        info.group_id = gid
        new = self.device_room_key(did)
        if old != new:
            self._room_changed(did, old, new)

    def _room_changed(self, did: int, old_key: int, new_key: int) -> None:
        """Qurilma boshqa ustozga o'tdi: eski darsdan chiqadi, yangi xonaning policy si yuboriladi."""
        old = self.room(old_key)
        if did in old.members:
            self._drop_member(old, did)
            self._save_live()
            self.broadcast_teachers({"type": "frames_clear", "device_ids": [did]}, old_key)
        old.locked.discard(did)
        for t in old.teachers:
            if t.viewing == did:
                t.viewing = None
        s = self.agents.get(did)
        if s:
            s.peer.send_json({"type": "policy", **self.room(new_key).policy})
        self.recompute_modes(old_key)
        self.recompute_modes(new_key)

    # ------------------------------------------------------------------ ustozlar (bosh admin boshqaradi)
    def staff_list(self) -> list[dict]:
        out = []
        for s in sorted(self.staff.values(), key=lambda x: x.name.lower()):
            cls = [c for c in self.classes.values() if c.owner == s.id]
            devs = [d for d, i in self.devices.items() if i.group_id in {c.id for c in cls}]
            r = self.rooms.get(s.id)
            out.append({"id": s.id, "name": s.name, "status": s.status, "created_at": s.created_at,
                        "classes": len(cls), "devices": len(devs), "online": sum(1 for d in devs if d in self.agents),
                        "lesson": bool(r and r.lesson_active), "connected": bool(r and r.teachers)})
        return out

    async def add_staff(self, uid, name, by: int | None = None) -> str | None:
        if not isinstance(uid, int) or isinstance(uid, bool) or uid <= 0:
            return "Telegram ID noto'g'ri"
        if uid in self.settings.teacher_ids:
            return "Bu foydalanuvchi — bosh admin"
        name = normalize_name(name)
        if not name:
            return "Ism bo'sh"
        if len(self.staff) >= MAX_TEACHERS:
            return f"Ustozlar soni {MAX_TEACHERS} tadan oshmasin"
        if uid in self.staff:
            return "Bu ustoz allaqachon qo'shilgan"
        if not await self.db.add_teacher(uid, name, by, self.clock()):
            return "Bu ustoz allaqachon qo'shilgan"
        self.staff[uid] = StaffInfo(uid, name, TEACHER_ACTIVE, self.clock(), by)
        self._reroute_owned(uid)
        await self.add_event("teacher", f"Yangi ustoz qo'shildi: {name}", None, room=ADMIN_ROOM)
        return None

    async def update_staff(self, uid: int, name=None, status: str | None = None) -> str | None:
        s = self.staff.get(uid)
        if s is None:
            return "Ustoz topilmadi"
        if status not in (None, TEACHER_ACTIVE, TEACHER_BLOCKED):
            return "Holat noto'g'ri"
        if name is not None:
            name = normalize_name(name)
            if not name:
                return "Ism bo'sh"
        await self.db.update_teacher(uid, name, status)
        if name:
            s.name = name
        if status and status != s.status:
            s.status = status
            if status == TEACHER_BLOCKED:
                await self._shutdown_room(uid, "blocked")
                await self.add_event("teacher", f"Ustoz bloklandi: {s.name}", None, room=ADMIN_ROOM)
            else:
                await self.add_event("teacher", f"Ustoz blokdan chiqarildi: {s.name}", None, room=ADMIN_ROOM)
        self.broadcast_state(ADMIN_ROOM)
        return None

    async def delete_staff(self, uid: int) -> bool:
        s = self.staff.get(uid)
        if s is None:
            return False
        await self._shutdown_room(uid, "removed")
        owned = [c for c in self.classes.values() if c.owner == uid]
        await self.db.delete_teacher(uid)  # sinflari bosh admin'ga o'tadi (bazada ham)
        for c in await self.db.list_classes():
            if c["id"] in self.classes:
                self.classes[c["id"]].owner = c["teacher_id"]
                self.classes[c["id"]].name = c["name"]
        del self.staff[uid]
        self._policies.pop(uid, None)
        self.rooms.pop(uid, None)
        for c in owned:
            for did, i in self.devices.items():
                if i.group_id == c.id and did in self.agents:
                    self.agents[did].peer.send_json({"type": "policy", **self.admin_room.policy})
        self.broadcast_state(ADMIN_ROOM)
        await self.add_event("teacher", f"Ustoz o'chirildi: {s.name} (sinflari bosh admin'ga o'tdi)",
                             None, room=ADMIN_ROOM)
        return True

    def _reroute_owned(self, uid: int) -> None:
        """Ustoz qayta qo'shilganda unga biriktirilgan sinflar (agar bo'lsa) yana uning xonasiga o'tadi."""
        for did, i in self.devices.items():
            if self.classes.get(i.group_id) and self.classes[i.group_id].owner == uid and did in self.agents:
                self.agents[did].peer.send_json({"type": "policy", **self.room(uid).policy})
        self.recompute_modes()
        self.broadcast_state()

    async def _shutdown_room(self, key: int, reason: str) -> None:
        """Ustoz bloklandi/o'chirildi: dars tugaydi (hamma ochiladi), paneli yopiladi."""
        r = self.rooms.get(key)
        if r is None:
            return
        if r.lesson_active:
            await self.stop_lesson("teacher", key)
        for t in list(r.teachers):
            t.peer.send_json({"type": "error", "message": "Ruxsat bekor qilindi", "fatal": True, "reason": reason})
            t.peer.close(CLOSE_AUTH, reason)
            self.teacher_disconnected(t)

    async def overview(self) -> dict:
        """Bosh admin paneli: statistika, ustozlar, sinflar, qurilmalar."""
        last_seen = {d.id: d.last_seen for d in await self.db.list_devices()}
        devices = []
        for did, i in sorted(self.devices.items(), key=lambda x: (x[1].name.lower(), x[0])):
            r = self.room_of(did)
            devices.append({"id": did, "name": i.name, "platform": i.platform, "group_id": i.group_id,
                            "online": did in self.agents, "locked": did in r.locked,
                            "in_lesson": r.lesson_active and did in r.members, "last_seen": last_seen.get(did)})
        classes = self.group_list(None)
        for c in classes:
            c["teacher_name"] = self.teacher_name(c["teacher_id"])
        admins = [{"id": uid, "name": self.names.get(uid, "Bosh admin")} for uid in sorted(self.settings.teacher_ids)]
        day_ago = self.clock() - 24 * 3600
        return {
            "stats": {"teachers": len(self.staff), "admins": len(admins), "classes": len(self.classes),
                      "devices": len(self.devices), "online": sum(1 for d in self.devices if d in self.agents),
                      "pending": len(self.pending),
                      "lessons": sum(1 for r in self.rooms.values() if r.lesson_active),
                      "alerts_24h": await self.db.count_events_since(day_ago, "alert")},
            "admins": admins, "teachers": self.staff_list(), "classes": classes, "devices": devices,
            "pending": self.pending_list(),
        }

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
        info = self.devices.setdefault(device_id, DeviceInfo(f"#{device_id}", platform, 0.0, self.default_class))
        info.platform = platform
        self.offline_since.pop(device_id, None)
        if self.in_lesson(device_id):
            self.seen_in_lesson.add(device_id)
        s.mode = self.desired_mode(device_id)
        peer.send_json({"type": "welcome", **self.welcome_payload(device_id)})
        self._share_to_new_agent(s)
        self.broadcast_state(self.device_room_key(device_id))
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
        self.broadcast_state(ADMIN_ROOM)
        return s

    def agent_disconnected(self, s: AgentSession, at: float | None = None) -> None:
        if not s.approved:
            if self.waiting.get(s.device_id) is s:
                del self.waiting[s.device_id]
                self.broadcast_state(ADMIN_ROOM)
            return
        if self.agents.get(s.device_id) is not s:
            return  # allaqachon almashtirilgan yoki o'chirilgan
        del self.agents[s.device_id]
        r = self.room_of(s.device_id)
        if r.share:
            r.share.showing.discard(s.device_id)
        if self.in_lesson(s.device_id):
            self.offline_since[s.device_id] = self.clock() if at is None else at
        # viewing saqlanadi: agent qayta ulansa big rejim davom etadi
        self.broadcast_state(r.key)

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
        elif kind == "activity":
            if self.in_lesson(s.device_id):
                self.agent_activity(s.device_id, msg)

    def agent_activity(self, device_id: int, msg: dict) -> None:
        """Faol oyna / ochiq oynalar → faqat shu xona ustozlariga (to'liq state emas — yengil xabar)."""
        cur = self.activity.setdefault(device_id, {})
        if isinstance(msg.get("app"), str):
            cur["app"] = msg["app"][:60]
        if isinstance(msg.get("title"), str):
            cur["title"] = msg["title"][:160]
        if isinstance(msg.get("windows"), list):
            cur["windows"] = [str(w)[:120] for w in msg["windows"][:12] if isinstance(w, str)]
        self.broadcast_teachers({"type": "activity", "device_id": device_id, **cur}, self.device_room_key(device_id))

    def agent_frame(self, s: AgentSession, data: bytes) -> str:
        """Kadrni faqat o'sha xonaning ustozlariga uzatadi. Natija: ok / too_big / no_lesson / bad / rate."""
        s.last_seen = self.clock()
        if len(data) > MAX_FRAME_BYTES:
            return "too_big"
        if not s.approved:
            return "pending"
        r = self.room_of(s.device_id)
        if not r.lesson_active:
            return "no_lesson"
        if s.device_id not in r.members:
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
            for t in r.teachers:
                t.peer.send_frame(out)
        else:
            for t in r.teachers:
                if t.viewing == s.device_id:
                    t.peer.send_big(out)  # navbatda faqat eng oxirgi katta kadr (sekin internetda kechikish yig'ilmaydi)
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
        room = self.device_room_key(s.device_id)
        await self.add_event("alert", text + detail, s.device_id, room=room)
        self.last_alert[s.device_id] = {"ts": self.clock(),
                                        "label": pretty_label(match) if kind == "blocked" else (process or title)[:40]}
        self.broadcast_state(room)
        self.alerts.submit(f"app:{room}", f"⚠️ {text} ({self.hm()})", s.device_id, to=self.recipients(room))

    # ------------------------------------------------------------------ ustozlar (panel ulanishlari)
    def teacher_connected(self, peer: Peer, teacher: Teacher, events: list[dict] | None = None) -> TeacherSession:
        key = self.room_key_for(teacher)
        if self.teacher_role(teacher) == ROLE_ADMIN and teacher.id != DEV_TEACHER_ID:
            self.names[teacher.id] = teacher.name
        r = self.room(key)
        ts = TeacherSession(peer, teacher, last_seen=self.clock(), room=key)
        r.teachers.append(ts)
        peer.send_json(self.state_message(teacher, key))
        peer.send_json({"type": "events", "items": events or []})
        if r.lesson_active:
            for did in r.members:
                frame = self.thumbs.get(did)
                if frame:
                    peer.send_frame(frame)
        self.recompute_modes(key)
        return ts

    def close_teacher_sessions(self, sid_hash: str) -> None:
        """Brauzerdan chiqildi — shu sessiya bilan ochilgan panel ulanishlari yopiladi."""
        for t in list(self.teachers):
            if t.teacher.sid_hash == sid_hash:
                t.peer.send_json({"type": "error", "message": "Sessiya tugadi", "fatal": True, "reason": "logout"})
                t.peer.close(CLOSE_AUTH, "logout")
                self.teacher_disconnected(t)

    def teacher_disconnected(self, ts: TeacherSession) -> None:
        r = self.rooms.get(ts.room)
        if r is not None and ts in r.teachers:
            r.teachers.remove(ts)
            if r.share and r.share.owner is ts:  # ustoz brauzeri uzildi — ulashish darhol tugaydi
                self.stop_share("teacher_left", r.key)
            self.recompute_modes(r.key)

    def _in_room(self, ids: list[int] | None, key: int) -> list[int]:
        return [d for d in ids or [] if d in self.devices and self.device_room_key(d) == key]

    async def teacher_command(self, ts: TeacherSession, msg: dict) -> None:
        ts.last_seen = self.clock()
        if not ts.bucket.allow():
            if ts.bucket.violations > MAX_RATE_VIOLATIONS:
                ts.peer.close(CLOSE_RATE, "rate limit")
            return
        key = ts.room
        kind = msg.get("type")
        err: str | None = None
        if kind == "ping":
            ts.peer.send_json({"type": "pong", "t": self.clock()})
        elif kind == "lesson_start":
            err = await self._lesson_start_cmd(ts, msg)
        elif kind in ("lesson_add", "lesson_remove"):
            ids = parse_ids(msg)
            fn = self.add_members if kind == "lesson_add" else self.remove_members
            count, err = await fn(ids or [], key)
            if not err:
                self._done(ts, f"{count} ta o'quvchi " + ("darsga qo'shildi" if kind == "lesson_add" else "darsdan chiqarildi"))
        elif kind == "lesson_stop":
            if not await self.stop_lesson("teacher", key):
                err = "Dars boshlanmagan"
        elif kind in ("lock", "unlock"):
            ids = parse_ids(msg)
            count, err = self.set_locked_many(ids or [], kind == "lock", key)
            if not err:
                who = self.name_of(ids[0]) if count == 1 and ids and len(ids) == 1 else f"{count} ta notebook"
                self._done(ts, f"{who} " + ("bloklandi" if kind == "lock" else "ochildi"))
        elif kind in ("lock_all", "unlock_all"):
            if msg.get("confirm") is not True:  # xavfli amal: panel tasdiq so'ragandan keyingina
                err = "Tasdiq kerak"
            else:
                count, err = self.set_locked_all(kind == "lock_all", key)
                if not err:
                    self._done(ts, f"Hammasi {'bloklandi' if kind == 'lock_all' else 'ochildi'} ({count} ta)")
        elif kind in ("approve", "reject"):
            if self.teacher_role(ts.teacher) != ROLE_ADMIN:
                err = "Faqat bosh admin qabul qiladi"
            elif kind == "approve":
                gid = msg.get("group_id")
                err = await self.approve_device(msg.get("device_id"), gid if isinstance(gid, int) else None)
            else:
                err = await self.reject_device(msg.get("device_id"))
        elif kind == "view":
            did = msg.get("device_id")
            ts.viewing = did if isinstance(did, int) and self._in_room([did], key) else None
            self.recompute_modes(key)
        elif kind == "share_start":
            err = self.start_share(ts, msg.get("targets"), bool(msg.get("thumbs")))
        elif kind == "share_stop":
            r = self.room(key)
            if r.share and r.share.owner is ts:
                self.stop_share("teacher", key)
        elif kind == "share_thumbs":
            err = self.set_share_thumbs(ts, bool(msg.get("on")))
        if err:
            ts.peer.send_json({"type": "error", "message": err})

    async def _lesson_start_cmd(self, ts: TeacherSession, msg: dict) -> str | None:
        """members: "all" (yoki yo'q) | [device_id] ; group_id: shu sinf (members yo'q bo'lsa — sinf o'quvchilari)."""
        key = ts.room
        if self.room(key).lesson_active:
            return "Dars allaqachon boshlangan"
        gid = msg.get("group_id")
        title = None
        if gid is not None:
            if not isinstance(gid, int) or gid not in self.room_classes(key):
                return "Sinf topilmadi"
            title = self.classes[gid].name
        raw = msg.get("members")
        if raw is None and gid is not None:
            members = [d for d, i in self.devices.items() if i.group_id == gid]
        elif raw in (None, "all"):
            members = None
        else:
            members = parse_ids({"device_ids": raw})
            if members is None:
                return "Hech kim tanlanmagan"
        if members is not None and not self._in_room(members, key):
            return "Hech kim tanlanmagan" if gid is None else "Sinfda o'quvchi yo'q"
        await self.start_lesson(ts.teacher.name, members, title, key)
        return None

    @staticmethod
    def _done(ts: TeacherSession, message: str) -> None:
        """Amal bajarildi — panelda qisqa xabar (toast)."""
        ts.peer.send_json({"type": "done", "message": message})

    # ------------------------------------------------------------------ dars va bloklash
    async def start_lesson(self, by: str = "", members: list[int] | None = None, title: str | None = None,
                           key: int = ADMIN_ROOM) -> bool:
        """members=None — xonadagi hamma qurilma. Darsga kirmaganlarga hech narsa yuborilmaydi."""
        r = self.room(key)
        if r.lesson_active:
            return False
        now = self.clock()
        mine = set(self.room_devices(key))
        r.lesson_started = now
        r.lesson_ends = now + self.settings.lesson_max_minutes * 60
        r.members = mine if members is None else {d for d in members if d in mine}
        r.lesson_title = title
        r.lesson_all = members is None
        r.locked.clear()
        for did in mine:
            self.thumbs.pop(did, None)
            self.last_alert.pop(did, None)
            self.activity.pop(did, None)
            self.offline_since.pop(did, None)
            self.offline_notified.discard(did)
            self.seen_in_lesson.discard(did)
        self.seen_in_lesson |= r.members & set(self.agents)
        self.alerts.forget(mine)
        for did in r.members & set(self.agents):
            self.agents[did].peer.send_json({"type": "lesson", **self.lesson_for_agent(did)})
        self.recompute_modes(key)
        self.broadcast_state(key)
        self._save_live()
        who = f"{title}, " if title else ""
        await self.add_event("lesson", f"Dars boshlandi ({self.hm(now)}, {who}{len(r.members)} o'quvchi)"
                             + (f" — {by}" if by else ""), room=key)
        return True

    async def add_members(self, ids: list[int], key: int = ADMIN_ROOM) -> tuple[int, str | None]:
        """Dars davomida o'quvchini qo'shish: dars xabari, rejim, (ulashish bo'lsa) ustoz ekrani."""
        r = self.room(key)
        if not r.lesson_active:
            return 0, "Dars boshlanmagan"
        if not ids:
            return 0, "Hech kim tanlanmagan"
        new = [d for d in self._in_room(ids, key) if d not in r.members]
        if not new:
            return 0, "Tanlanganlar allaqachon darsda" if self._in_room(ids, key) else "Qurilma topilmadi"
        r.members.update(new)
        for did in new:
            s = self.agents.get(did)
            if s:
                self.seen_in_lesson.add(did)
                s.peer.send_json({"type": "lesson", **self.lesson_for_agent(did)})
                self._share_to_new_agent(s)
        self.recompute_modes(key)
        self.broadcast_state(key)
        self._save_live()
        await self.add_event("lesson", self._names_text(new) + " darsga qo'shildi", room=key)
        return len(new), None

    def _drop_member(self, r: Room, did: int) -> None:
        r.members.discard(did)
        r.locked.discard(did)
        self.thumbs.pop(did, None)
        self.activity.pop(did, None)
        self.last_alert.pop(did, None)
        self.offline_since.pop(did, None)
        self.seen_in_lesson.discard(did)
        self.offline_notified.discard(did)
        for t in r.teachers:
            if t.viewing == did:
                t.viewing = None
        if r.share:
            r.share.showing.discard(did)
            if r.share.targets is not None:
                r.share.targets.discard(did)
        s = self.agents.get(did)
        if s:  # agent "dars tugadi" deb biladi: ochiladi, ulashish oynasi yopiladi, kadr yubormaydi
            s.mode = MODE_IDLE
            s.peer.send_json({"type": "lesson", "active": False, "remaining_s": None})
            s.peer.send_json({"type": "mode", "mode": MODE_IDLE})
        if r.share and r.share.targets is not None and not r.share.targets:
            self.stop_share("teacher", r.key)  # tanlanganlarning hammasi chiqdi

    async def remove_members(self, ids: list[int], key: int = ADMIN_ROOM) -> tuple[int, str | None]:
        """Darsdan chiqarish: agent darhol jim (belgi yo'qoladi, ochiladi, ekran olinmaydi)."""
        r = self.room(key)
        if not r.lesson_active:
            return 0, "Dars boshlanmagan"
        if not ids:
            return 0, "Hech kim tanlanmagan"
        gone = [d for d in ids if d in r.members]
        if not gone:
            return 0, "Tanlanganlar darsda emas"
        for did in gone:
            self._drop_member(r, did)
        self.broadcast_teachers({"type": "frames_clear", "device_ids": gone}, key)
        self.recompute_modes(key)
        self.broadcast_state(key)
        self._save_live()
        await self.add_event("lesson", self._names_text(gone) + " darsdan chiqarildi", room=key)
        return len(gone), None

    def _names_text(self, ids: list[int]) -> str:
        names = [self.name_of(d) for d in ids]
        return ", ".join(names) if len(names) <= 3 else f"{', '.join(names[:3])} va yana {len(names) - 3} ta"

    async def stop_lesson(self, reason: str = "teacher", key: int = ADMIN_ROOM) -> bool:
        r = self.rooms.get(key)
        if r is None or not r.lesson_active:
            return False
        self.stop_share("lesson_end", key)
        members = r.members
        r.lesson_started = r.lesson_ends = None
        r.members = set()
        r.lesson_title = None
        r.lesson_all = False
        unlocked = len(r.locked)
        r.locked.clear()
        for did in members:  # xotiradagi kadrlar va faol oyna ma'lumoti o'chiriladi
            self.thumbs.pop(did, None)
            self.activity.pop(did, None)
            self.last_alert.pop(did, None)
            self.offline_since.pop(did, None)
            self.offline_notified.discard(did)
            self.seen_in_lesson.discard(did)
        for t in r.teachers:
            t.viewing = None
        for did, s in self.agents.items():
            if did not in members:
                continue  # darsda bo'lmaganlar (va boshqa ustozlarning o'quvchilari) bezovta qilinmaydi
            s.mode = MODE_IDLE
            s.peer.send_json({"type": "lesson", "active": False, "remaining_s": None})
            s.peer.send_json({"type": "lock", "locked": False})
            s.peer.send_json({"type": "mode", "mode": MODE_IDLE})
        self.broadcast_teachers({"type": "frames_clear"}, key)
        self.broadcast_state(key)
        self._save_live()
        if reason == "auto":
            text = (f"Dars avtomatik tugatildi ({self.settings.lesson_max_minutes} daqiqa o'tdi). "
                    "Barcha qurilmalar ochildi.")
            self.alerts.spawn(self.notifier.info("⏰ " + text, to=self.recipients(key)))
        else:
            text = f"Dars tugadi ({self.hm()})" + (f", {unlocked} ta qurilma ochildi" if unlocked else "")
        await self.add_event("lesson", text, room=key)
        return True

    def set_locked(self, device_id, locked: bool, key: int | None = None) -> str | None:
        """Bitta qurilma (key berilmasa — qurilmaning o'z xonasi). Xato bo'lsa matn qaytaradi."""
        if not isinstance(device_id, int) or isinstance(device_id, bool):
            r = self.room(ADMIN_ROOM if key is None else key)
            return "Qurilma topilmadi" if r.lesson_active else "Dars boshlanmagan"
        if key is None:
            key = self.device_room_key(device_id)
        return self.set_locked_many([device_id], locked, key)[1]

    def set_locked_many(self, ids: list[int], locked: bool, key: int = ADMIN_ROOM) -> tuple[int, str | None]:
        """Faqat ro'yxatdagi va SHU XONADAGI qurilmalar. Bo'sh ro'yxat — hech narsa qilinmaydi (xato)."""
        r = self.room(key)
        if not r.lesson_active:
            return 0, "Dars boshlanmagan"
        if not ids:
            return 0, "Hech kim tanlanmagan"
        known = self._in_room(ids, key)
        if not known:
            return 0, "Qurilma topilmadi"
        valid = [d for d in known if d in r.members]  # darsda bo'lmagan notebook bloklanmaydi
        if not valid:
            return 0, "O'quvchi darsda emas" if len(known) == 1 else "Tanlanganlar darsda emas"
        for did in valid:
            if locked:
                r.locked.add(did)
            else:
                r.locked.discard(did)
            s = self.agents.get(did)
            if s:
                s.peer.send_json({"type": "lock", "locked": locked})
        self.broadcast_state(key)
        self._save_live()
        return len(valid), None

    def set_locked_all(self, locked: bool, key: int = ADMIN_ROOM) -> tuple[int, str | None]:
        """Xonadagi hammasi (panel tasdiq so'raydi, bot — alohida buyruq)."""
        r = self.room(key)
        if not r.lesson_active:
            return 0, "Dars boshlanmagan"
        if not r.members:
            return 0, None
        return self.set_locked_many(sorted(r.members), locked, key)

    # ------------------------------------------------------------------ ustoz ekranini ulashish
    def share_targets(self, device_id: int) -> bool:
        if device_id not in self.devices:
            return False
        r = self.room_of(device_id)
        sh = r.share
        return bool(sh) and device_id in r.members and (sh.targets is None or device_id in sh.targets)

    def share_target_ids(self, key: int = ADMIN_ROOM) -> list[int]:
        """Hozir ulashishni olishi kerak bo'lgan online (tasdiqlangan) agentlar."""
        return [did for did in self.agents if self.device_room_key(did) == key and self.share_targets(did)]

    def share_info(self, teacher: Teacher | None = None, key: int = ADMIN_ROOM) -> dict:
        sh = self.room(key).share
        if not sh:
            return {"active": False}
        online = self.share_target_ids(key)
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
        sh = self.room_of(s.device_id).share
        if sh and self.share_targets(s.device_id):
            sh.sent_at[s.device_id] = self.clock()
            sh.first_ms.pop(s.device_id, None)
            sh.resent.pop(s.device_id, None)
            s.peer.send_json({"type": "share", "active": True})
            if sh.frame:
                s.peer.send_share(sh.frame)

    def start_share(self, ts: TeacherSession, targets, thumbs: bool = False) -> str | None:
        """targets: "all" yoki device_id ro'yxati. Ulashish davom etayotganda qayta chaqirilsa — maqsadlar yangilanadi."""
        key = ts.room
        r = self.room(key)
        if not r.lesson_active:
            return "Avval darsni boshlang"
        if r.share and r.share.owner is not ts:
            return f"{r.share.owner.teacher.name} ekranini ulashmoqda"
        if targets == "all":  # aniq "all" kerak: maqsadsiz buyruq hech kimga ko'rsatmaydi
            new_targets = None
        elif isinstance(targets, list) and all(isinstance(x, int) for x in targets):
            new_targets = {x for x in targets if x in r.members}
            if not new_targets:
                return "Tanlanganlar darsda emas" if self._in_room(targets, key) else "Hech kim tanlanmagan"
        else:
            return "Noto'g'ri ro'yxat"
        before = set(self.share_target_ids(key)) if r.share else set()
        if r.share is None:
            r.share = ShareState(ts, new_targets, started_at=self.clock(), thumbs=thumbs)
            who = "hammaga" if new_targets is None else f"{len(new_targets)} ta o'quvchiga"
            self.alerts.spawn(self.add_event("share", f"{ts.teacher.name} ekranini ulashmoqda ({who})", room=key))
        else:
            r.share.targets, r.share.thumbs = new_targets, thumbs
        after = set(self.share_target_ids(key))
        for did in after - before:
            self._share_to_new_agent(self.agents[did])
        for did in before - after:
            self.agents[did].peer.send_json({"type": "share", "active": False})
            r.share.showing.discard(did)
        self.recompute_modes(key)
        self.broadcast_state(key)
        return None

    def stop_share(self, reason: str = "teacher", key: int = ADMIN_ROOM) -> bool:
        """reason: teacher | teacher_left | lesson_end | bot. Xonadagi agentlarda oyna darhol yopiladi."""
        r = self.rooms.get(key)
        sh = r.share if r else None
        if sh is None:
            return False
        targets = [did for did in self.agents if self.device_room_key(did) == key and did in r.members
                   and (sh.targets is None or did in sh.targets)]
        r.share = None  # avval holat: recompute_modes thumb ga qaytarsin
        for did in targets:  # darsda bo'lmaganlar bezovta qilinmaydi
            self.agents[did].peer.send_json({"type": "share", "active": False})
        self.recompute_modes(key)
        self.broadcast_state(key)
        mins = max(1, round((self.clock() - sh.started_at) / 60))
        why = {"teacher_left": " (ustoz brauzeri uzildi)", "lesson_end": " (dars tugadi)",
               "bot": " (bot orqali to'xtatildi)"}.get(reason, "")
        self.alerts.spawn(self.add_event("share", f"Ekran ulashish tugadi — {mins} daq.{why}", room=key))
        return True

    def set_share_thumbs(self, ts: TeacherSession, on: bool) -> str | None:
        r = self.room(ts.room)
        if not r.share or r.share.owner is not ts:
            return "Ulashish yo'q"
        r.share.thumbs = on
        self.recompute_modes(ts.room)
        self.broadcast_state(ts.room)
        return None

    def teacher_frame(self, ts: TeacherSession, data: bytes) -> str:
        """Ustoz brauzeridan kelgan ekran kadri → xonadagi maqsad agentlarga (diskka yozilmaydi)."""
        ts.last_seen = self.clock()
        r = self.room(ts.room)
        sh = r.share
        if not sh or sh.owner is not ts or not r.lesson_active:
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
        for did in self.share_target_ids(ts.room):
            self.agents[did].peer.send_share(sh.frame)
        return "ok"

    def _share_status(self, device_id: int, showing: bool, shown: bool = False) -> None:
        if device_id not in self.devices:
            return
        r = self.room_of(device_id)
        sh = r.share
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
            self.broadcast_state(r.key)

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
                self.broadcast_state(ADMIN_ROOM)
        # 2) javobsiz ustoz ulanishlari
        for t in list(self.teachers):
            if now - t.last_seen > TEACHER_TIMEOUT_S:
                t.peer.close(CLOSE_TIMEOUT, "timeout")
                self.teacher_disconnected(t)
        for r in list(self.rooms.values()):
            if not r.lesson_active:
                continue
            self._share_repair(r, now)
            # 3) dars vaqtida 30 s dan ko'p offline → shu xona ustoziga Telegram
            for did, since in list(self.offline_since.items()):
                if (did in r.members and did in self.seen_in_lesson and did not in self.offline_notified
                        and now - since > OFFLINE_AFTER_S):
                    self.offline_notified.add(did)
                    text = f"{self.name_of(did)}: agent o'chdi / aloqa uzildi ({self.hm(since)})"
                    await self.add_event("offline", text, did, room=r.key)
                    self.alerts.submit(f"offline:{r.key}", f"⚠️ {text}", None, to=self.recipients(r.key))
            # 4) xavfsizlik: dars LESSON_MAX_MINUTES dan oshsa avtomatik tugaydi
            if now >= r.lesson_ends:
                await self.stop_lesson("auto", r.key)
        # 5) yig'ilgan alertlar
        self.alerts.flush()

    def _share_repair(self, r: Room, now: float) -> None:
        """Ulashish ochilgan, lekin 1-kadr ekranda ko'ringani tasdiqlanmagan agentga oxirgi kadr qayta yuboriladi.
        Eski agentlar (v1.2.0) "shown" yubormaydi va oyna ochilishidan oldin kelgan kadrni tashlab yuboradi —
        statik slaydda o'quvchi "ochilmoqda…" da qotib qolardi. Yangi agentlar tasdiqlaydi — ularga qo'shimcha trafik yo'q."""
        sh = r.share
        if not sh or not sh.frame:
            return
        for did in self.share_target_ids(r.key):
            if did in sh.first_ms or sh.resent.get(did, 0) >= SHARE_RESEND_MAX:
                continue
            if now - sh.sent_at.get(did, now) >= SHARE_RESEND_AFTER_S * (sh.resent.get(did, 0) + 1):
                sh.resent[did] = sh.resent.get(did, 0) + 1
                self.agents[did].peer.send_share(sh.frame)

    async def shutdown(self) -> None:
        for s in list(self.agents.values()) + list(self.waiting.values()):
            s.peer.close(1001, "server shutdown")
        for t in list(self.teachers):
            t.peer.close(1001, "server shutdown")
        await self.alerts.drain()
