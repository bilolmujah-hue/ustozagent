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
    last_seen REAL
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
        await self.conn.commit()

    async def close(self) -> None:
        if self.conn:
            await self.conn.close()
            self.conn = None

    # --- qurilmalar ---
    async def add_device(self, name: str, token_hash: str, platform: str) -> int:
        cur = await self.conn.execute(
            "INSERT INTO devices(name, token_hash, platform, created_at) VALUES (?,?,?,?)",
            (name, token_hash, platform, time.time()),
        )
        await self.conn.commit()
        return cur.lastrowid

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
