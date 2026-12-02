"""SQLite (aiosqlite): qurilmalar, sozlamalar, voqealar. Kadrlar bu yerga HECH QACHON yozilmaydi."""
from __future__ import annotations

import json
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
"""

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
    group_id: int | None = None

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

    async def _migrate(self) -> None:
        """Eski bazalar (v1.0.0): devices.status ustuni yo'q — hammasi tasdiqlangan hisoblanadi."""
        async with self.conn.execute("PRAGMA table_info(devices)") as cur:
            cols = {r["name"] for r in await cur.fetchall()}
        if "status" not in cols:
            await self.conn.execute(
                "ALTER TABLE devices ADD COLUMN status TEXT NOT NULL DEFAULT 'approved'")
        if "group_id" not in cols:  # v1.3.0: guruhlar (sinflar)
            await self.conn.execute("ALTER TABLE devices ADD COLUMN group_id INTEGER")

    async def close(self) -> None:
        if self.conn:
            await self.conn.close()
            self.conn = None

    # --- qurilmalar ---
    async def add_device(self, name: str, token_hash: str, platform: str,
                         status: str = STATUS_APPROVED, created_at: float | None = None) -> int:
        cur = await self.conn.execute(
            "INSERT INTO devices(name, token_hash, platform, created_at, status) VALUES (?,?,?,?,?)",
            (name, token_hash, platform, time.time() if created_at is None else created_at, status),
        )
        await self.conn.commit()
        return cur.lastrowid

    async def set_status(self, device_id: int, status: str) -> bool:
        cur = await self.conn.execute("UPDATE devices SET status=? WHERE id=?", (status, device_id))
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

    async def set_device_group(self, device_ids: list[int], group_id: int | None) -> None:
        await self.conn.executemany("UPDATE devices SET group_id=? WHERE id=?", [(group_id, d) for d in device_ids])
        await self.conn.commit()

    # --- guruhlar (sinflar) ---
    async def list_groups(self) -> list[dict]:
        async with self.conn.execute("SELECT id, name, created_at FROM groups ORDER BY name COLLATE NOCASE") as cur:
            return [dict(r) for r in await cur.fetchall()]

    async def add_group(self, name: str, created_at: float | None = None) -> int | None:
        """Nom band bo'lsa None."""
        try:
            cur = await self.conn.execute("INSERT INTO groups(name, created_at) VALUES (?,?)",
                                          (name, time.time() if created_at is None else created_at))
        except aiosqlite.IntegrityError:
            return None
        await self.conn.commit()
        return cur.lastrowid

    async def rename_group(self, group_id: int, name: str) -> bool | None:
        """True — o'zgardi, False — topilmadi, None — nom band."""
        try:
            cur = await self.conn.execute("UPDATE groups SET name=? WHERE id=?", (name, group_id))
        except aiosqlite.IntegrityError:
            return None
        await self.conn.commit()
        return cur.rowcount > 0

    async def delete_group(self, group_id: int) -> bool:
        cur = await self.conn.execute("DELETE FROM groups WHERE id=?", (group_id,))
        await self.conn.execute("UPDATE devices SET group_id=NULL WHERE group_id=?", (group_id,))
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
    async def add_event(self, kind: str, text: str, device_id: int | None, ts: float) -> int:
        cur = await self.conn.execute(
            "INSERT INTO events(ts, device_id, kind, text) VALUES (?,?,?,?)", (ts, device_id, kind, text))
        event_id = cur.lastrowid
        await self.conn.execute(
            "DELETE FROM events WHERE id <= (SELECT id FROM events ORDER BY id DESC LIMIT 1 OFFSET ?)",
            (EVENTS_KEEP,),
        )
        await self.conn.commit()
        return event_id

    async def recent_events(self, limit: int = 50) -> list[dict]:
        async with self.conn.execute(
            "SELECT id, ts, device_id, kind, text FROM events ORDER BY id DESC LIMIT ?", (limit,)
        ) as cur:
            rows = await cur.fetchall()
        return [dict(r) for r in reversed(rows)]
