"""SQLite (aiosqlite): ustozlar, sinflar, qurilmalar, sozlamalar, voqealar.

Kadrlar bu yerga HECH QACHON yozilmaydi.

Rollar (v2.0): bosh admin — env TEACHER_IDS (bazada emas); ustozlar — `teachers` jadvali (admin qo'shadi);
sinflar — `classes` (har birining egasi `teacher_id`, NULL — admin sinfi) va o'z ulanish kodi `code`.
Qurilma bitta sinfda (`devices.class_id`). Eski `groups` jadvali faqat migratsiya uchun qoladi.
"""
from __future__ import annotations

import json
import secrets
import time
from dataclasses import dataclass
from pathlib import Path

import aiosqlite

SCHEMA = """
CREATE TABLE IF NOT EXISTS devices (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    token_hash TEXT NOT NULL,
    platform TEXT NOT NULL DEFAULT 'windows',
    created_at REAL NOT NULL,
    last_seen REAL,
    status TEXT NOT NULL DEFAULT 'approved',  -- 'pending' (ustoz tasdig'ini kutmoqda) | 'approved'
    group_id INTEGER                          -- sinf/guruh (groups.id) yoki NULL
);
CREATE TABLE IF NOT EXISTS groups (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    device_id INTEGER,
    kind TEXT NOT NULL,
    text TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS teachers (
    id INTEGER PRIMARY KEY,                  -- Telegram user id
    name TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active',   -- 'active' | 'blocked'
    created_at REAL NOT NULL,
    added_by INTEGER
);
CREATE TABLE IF NOT EXISTS classes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    teacher_id INTEGER,                      -- egasi (teachers.id); NULL — bosh admin sinfi
    name TEXT NOT NULL,
    code TEXT NOT NULL UNIQUE,               -- sinfga ulanish kodi (o'quvchi agenti shu bilan ulanadi)
    is_default INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS classes_owner_name ON classes(IFNULL(teacher_id, 0), name COLLATE NOCASE);
"""

SCHEMA_VERSION = 2
DEFAULT_CLASS_NAME = "Default"
# Ulanish kodi: o'quvchi qo'lda yozishi mumkin — 0/O, 1/I/L kabi chalkash belgilar yo'q
CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
CODE_LEN = 8
TEACHER_ACTIVE, TEACHER_BLOCKED = "active", "blocked"


def new_class_code() -> str:
    return "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LEN))


def normalize_code(raw: str) -> str:
    """Foydalanuvchi yozgan kod: bo'sh joy/chiziqchasiz, katta harf ("k3p9-qx7a" → "K3P9QX7A")."""
    return "".join(ch for ch in str(raw or "").upper() if ch.isalnum())[:32]


EVENTS_KEEP = 500
STATUS_PENDING, STATUS_APPROVED = "pending", "approved"

DEFAULT_BLOCKLIST = [
    "youtube", "roblox", "minecraft", "steam", "epic games", "tiktok", "instagram",
    "telegram", "discord", "facebook", "vk", "twitch", "netflix", ".io",
]
DEFAULT_POLICY = {"mode": "blocklist", "blocklist": DEFAULT_BLOCKLIST, "whitelist": []}


@dataclass
class Device:
    id: int
    name: str
    token_hash: str
    platform: str
    created_at: float
    last_seen: float | None
    status: str = STATUS_APPROVED
    group_id: int | None = None   # eski (v1.3) guruh ustuni — faqat migratsiya
    class_id: int | None = None

    @property
    def approved(self) -> bool:
        return self.status == STATUS_APPROVED


class Database:
    def __init__(self, path: str):
        self.path = path
        self.conn: aiosqlite.Connection | None = None

    async def open(self) -> None:
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.conn = await aiosqlite.connect(self.path)
        self.conn.row_factory = aiosqlite.Row
        await self.conn.execute("PRAGMA journal_mode=WAL")
        await self.conn.executescript(SCHEMA)
        await self._migrate()
        await self.conn.commit()

    async def _columns(self, table: str) -> set[str]:
        async with self.conn.execute(f"PRAGMA table_info({table})") as cur:
            return {r["name"] for r in await cur.fetchall()}

    async def _migrate(self) -> None:
        """Eski bazalar ma'lumot yo'qotmasdan yangilanadi (har ishga tushishda xavfsiz — idempotent)."""
        cols = await self._columns("devices")
        if "status" not in cols:  # v1.0.0: hammasi tasdiqlangan hisoblanadi
            await self.conn.execute(
                "ALTER TABLE devices ADD COLUMN status TEXT NOT NULL DEFAULT 'approved'")
        if "group_id" not in cols:  # v1.3.0: guruhlar
            await self.conn.execute("ALTER TABLE devices ADD COLUMN group_id INTEGER")
        if "class_id" not in cols:  # v2.0: sinflar
            await self.conn.execute("ALTER TABLE devices ADD COLUMN class_id INTEGER")
        if "room" not in await self._columns("events"):  # v2.0: voqea qaysi ustozniki (0 — admin)
            await self.conn.execute("ALTER TABLE events ADD COLUMN room INTEGER NOT NULL DEFAULT 0")
        async with self.conn.execute("PRAGMA user_version") as cur:
            version = (await cur.fetchone())[0]
        if version < 2:
            # v1.3 guruhlari → admin sinflari (id saqlanadi), har biriga ulanish kodi
            async with self.conn.execute("SELECT id, name, created_at FROM groups") as cur:
                old = await cur.fetchall()
            for g in old:
                await self.conn.execute(
                    "INSERT OR IGNORE INTO classes(id, teacher_id, name, code, created_at) VALUES (?,NULL,?,?,?)",
                    (g["id"], g["name"], await self._free_code(), g["created_at"]))
            await self.conn.execute(
                "UPDATE devices SET class_id = group_id WHERE class_id IS NULL AND group_id IN (SELECT id FROM classes)")
        default_id = await self._ensure_default_class()
        # tasdiqlangan, lekin sinfsiz qurilmalar (eski bazadagi hamma qurilmalar shu) → "Default"
        await self.conn.execute(
            "UPDATE devices SET class_id=? WHERE status=? AND (class_id IS NULL OR class_id NOT IN (SELECT id FROM classes))",
            (default_id, STATUS_APPROVED))
        if version < SCHEMA_VERSION:
            await self.conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")

    async def _free_code(self) -> str:
        while True:
            code = new_class_code()
            async with self.conn.execute("SELECT 1 FROM classes WHERE code=?", (code,)) as cur:
                if await cur.fetchone() is None:
                    return code

    async def _ensure_default_class(self) -> int:
        async with self.conn.execute("SELECT id FROM classes WHERE is_default=1 ORDER BY id LIMIT 1") as cur:
            row = await cur.fetchone()
        if row:
            return row["id"]
        async with self.conn.execute(
                "SELECT id FROM classes WHERE teacher_id IS NULL AND name=? COLLATE NOCASE", (DEFAULT_CLASS_NAME,)) as cur:
            row = await cur.fetchone()
        if row:  # eski "Default" guruhi bor edi — o'sha standart bo'ladi
            await self.conn.execute("UPDATE classes SET is_default=1 WHERE id=?", (row["id"],))
            return row["id"]
        cur = await self.conn.execute(
            "INSERT INTO classes(teacher_id, name, code, is_default, created_at) VALUES (NULL,?,?,1,?)",
            (DEFAULT_CLASS_NAME, await self._free_code(), time.time()))
        return cur.lastrowid

    async def close(self) -> None:
        if self.conn:
            await self.conn.close()
            self.conn = None

    # --- qurilmalar ---
    async def add_device(self, name: str, token_hash: str, platform: str,
                         status: str = STATUS_APPROVED, created_at: float | None = None,
                         class_id: int | None = None) -> int:
        cur = await self.conn.execute(
            "INSERT INTO devices(name, token_hash, platform, created_at, status, class_id) VALUES (?,?,?,?,?,?)",
            (name, token_hash, platform, time.time() if created_at is None else created_at, status, class_id),
        )
        await self.conn.commit()
        return cur.lastrowid

    async def set_status(self, device_id: int, status: str, class_id: int | None = None) -> bool:
        cur = await self.conn.execute("UPDATE devices SET status=?, class_id=COALESCE(?, class_id) WHERE id=?",
                                      (status, class_id, device_id))
        await self.conn.commit()
        return cur.rowcount > 0

    async def delete_pending_before(self, ts: float) -> list[int]:
        """Uzoq vaqt tasdiqlanmagan so'rovlarni o'chiradi."""
        async with self.conn.execute(
                "SELECT id FROM devices WHERE status=? AND created_at < ?", (STATUS_PENDING, ts)) as cur:
            ids = [r["id"] for r in await cur.fetchall()]
        if ids:
            await self.conn.executemany("DELETE FROM devices WHERE id=?", [(i,) for i in ids])
            await self.conn.commit()
        return ids

    async def get_device(self, device_id: int) -> Device | None:
        async with self.conn.execute("SELECT * FROM devices WHERE id=?", (device_id,)) as cur:
            row = await cur.fetchone()
        return Device(**dict(row)) if row else None

    async def list_devices(self) -> list[Device]:
        async with self.conn.execute("SELECT * FROM devices ORDER BY name COLLATE NOCASE, id") as cur:
            rows = await cur.fetchall()
        return [Device(**dict(r)) for r in rows]

    async def rename_device(self, device_id: int, name: str) -> bool:
        cur = await self.conn.execute("UPDATE devices SET name=? WHERE id=?", (name, device_id))
        await self.conn.commit()
        return cur.rowcount > 0

    async def delete_device(self, device_id: int) -> bool:
        cur = await self.conn.execute("DELETE FROM devices WHERE id=?", (device_id,))
        await self.conn.commit()
        return cur.rowcount > 0

    async def touch_device(self, device_id: int, platform: str | None = None) -> None:
        if platform:
            await self.conn.execute(
                "UPDATE devices SET last_seen=?, platform=? WHERE id=?", (time.time(), platform, device_id))
        else:
            await self.conn.execute("UPDATE devices SET last_seen=? WHERE id=?", (time.time(), device_id))
        await self.conn.commit()

    async def set_device_class(self, device_ids: list[int], class_id: int) -> None:
        await self.conn.executemany("UPDATE devices SET class_id=? WHERE id=?", [(class_id, d) for d in device_ids])
        await self.conn.commit()

    # --- sinflar ---
    async def list_classes(self) -> list[dict]:
        async with self.conn.execute(
                "SELECT id, teacher_id, name, code, is_default, created_at FROM classes"
                " ORDER BY name COLLATE NOCASE, id") as cur:
            return [dict(r) for r in await cur.fetchall()]

    async def add_class(self, name: str, teacher_id: int | None, created_at: float | None = None) -> dict | None:
        """Shu ustozda bunday nom bo'lsa None."""
        code = await self._free_code()
        ts = time.time() if created_at is None else created_at
        try:
            cur = await self.conn.execute(
                "INSERT INTO classes(teacher_id, name, code, created_at) VALUES (?,?,?,?)", (teacher_id, name, code, ts))
        except aiosqlite.IntegrityError:
            return None
        await self.conn.commit()
        return {"id": cur.lastrowid, "teacher_id": teacher_id, "name": name, "code": code, "is_default": 0,
                "created_at": ts}

    async def rename_class(self, class_id: int, name: str) -> bool | None:
        """True — o'zgardi, False — topilmadi, None — nom band."""
        try:
            cur = await self.conn.execute("UPDATE classes SET name=? WHERE id=?", (name, class_id))
        except aiosqlite.IntegrityError:
            return None
        await self.conn.commit()
        return cur.rowcount > 0

    async def set_class_owner(self, class_id: int, teacher_id: int | None) -> bool | None:
        """None — yangi egasida shu nomli sinf bor."""
        try:
            cur = await self.conn.execute("UPDATE classes SET teacher_id=? WHERE id=?", (teacher_id, class_id))
        except aiosqlite.IntegrityError:
            return None
        await self.conn.commit()
        return cur.rowcount > 0

    async def new_class_code(self, class_id: int) -> str | None:
        code = await self._free_code()
        cur = await self.conn.execute("UPDATE classes SET code=? WHERE id=?", (code, class_id))
        await self.conn.commit()
        return code if cur.rowcount else None

    async def delete_class(self, class_id: int, move_to: int) -> bool:
        """Sinf o'chadi, qurilmalari `move_to` (Default) sinfiga o'tadi — hech narsa yo'qolmaydi."""
        cur = await self.conn.execute("DELETE FROM classes WHERE id=? AND is_default=0", (class_id,))
        if cur.rowcount:
            await self.conn.execute("UPDATE devices SET class_id=? WHERE class_id=?", (move_to, class_id))
        await self.conn.commit()
        return cur.rowcount > 0

    async def release_classes(self, teacher_id: int) -> None:
        """Ustoz o'chirildi — sinflari admin'ga o'tadi (nom to'qnashsa, nomiga ustoz ismi qo'shiladi)."""
        async with self.conn.execute("SELECT id, name FROM classes WHERE teacher_id=?", (teacher_id,)) as cur:
            rows = await cur.fetchall()
        for r in rows:
            try:
                await self.conn.execute("UPDATE classes SET teacher_id=NULL WHERE id=?", (r["id"],))
            except aiosqlite.IntegrityError:
                await self.conn.execute("UPDATE classes SET teacher_id=NULL, name=? WHERE id=?",
                                        (f"{r['name']} ({teacher_id})"[:40], r["id"]))
        await self.conn.commit()

    # --- ustozlar (bosh admin qo'shadi) ---
    async def list_teachers(self) -> list[dict]:
        async with self.conn.execute(
                "SELECT id, name, status, created_at, added_by FROM teachers ORDER BY name COLLATE NOCASE") as cur:
            return [dict(r) for r in await cur.fetchall()]

    async def add_teacher(self, teacher_id: int, name: str, added_by: int | None,
                          created_at: float | None = None) -> bool:
        try:
            await self.conn.execute(
                "INSERT INTO teachers(id, name, status, created_at, added_by) VALUES (?,?,?,?,?)",
                (teacher_id, name, TEACHER_ACTIVE, time.time() if created_at is None else created_at, added_by))
        except aiosqlite.IntegrityError:
            return False
        await self.conn.commit()
        return True

    async def update_teacher(self, teacher_id: int, name: str | None = None, status: str | None = None) -> bool:
        cur = await self.conn.execute(
            "UPDATE teachers SET name=COALESCE(?, name), status=COALESCE(?, status) WHERE id=?",
            (name, status, teacher_id))
        await self.conn.commit()
        return cur.rowcount > 0

    async def delete_teacher(self, teacher_id: int) -> bool:
        await self.release_classes(teacher_id)
        cur = await self.conn.execute("DELETE FROM teachers WHERE id=?", (teacher_id,))
        await self.conn.commit()
        return cur.rowcount > 0

    # --- sozlamalar ---
    async def get_setting(self, key: str, default=None):
        async with self.conn.execute("SELECT value FROM settings WHERE key=?", (key,)) as cur:
            row = await cur.fetchone()
        return json.loads(row["value"]) if row else default

    async def set_setting(self, key: str, value) -> None:
        await self.conn.execute(
            "INSERT INTO settings(key, value) VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (key, json.dumps(value, ensure_ascii=False)),
        )
        await self.conn.commit()

    # --- voqealar (alert lentasi) ---
    async def add_event(self, kind: str, text: str, device_id: int | None, ts: float, room: int = 0) -> int:
        cur = await self.conn.execute(
            "INSERT INTO events(ts, device_id, kind, text, room) VALUES (?,?,?,?,?)", (ts, device_id, kind, text, room))
        event_id = cur.lastrowid
        await self.conn.execute(
            "DELETE FROM events WHERE id <= (SELECT id FROM events ORDER BY id DESC LIMIT 1 OFFSET ?)",
            (EVENTS_KEEP,),
        )
        await self.conn.commit()
        return event_id

    async def recent_events(self, limit: int = 50, room: int | None = 0) -> list[dict]:
        """room — faqat shu ustozning voqealari (boshqa ustoz lentasi ko'rinmaydi); None — hammasi (statistika)."""
        where, args = ("WHERE room=?", (room, limit)) if room is not None else ("", (limit,))
        async with self.conn.execute(
            f"SELECT id, ts, device_id, kind, text FROM events {where} ORDER BY id DESC LIMIT ?", args
        ) as cur:
            rows = await cur.fetchall()
        return [dict(r) for r in reversed(rows)]

    async def count_events_since(self, ts: float, kind: str) -> int:
        async with self.conn.execute("SELECT COUNT(*) FROM events WHERE ts>=? AND kind=?", (ts, kind)) as cur:
            return (await cur.fetchone())[0]
