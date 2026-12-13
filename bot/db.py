"""SQLite storage (aiosqlite)."""
from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass
from pathlib import Path

import aiosqlite

log = logging.getLogger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY,
    language TEXT,
    first_seen INTEGER NOT NULL,
    last_seen INTEGER NOT NULL,
    banned INTEGER NOT NULL DEFAULT 0,
    blocked_bot INTEGER NOT NULL DEFAULT 0,
    ban_notified INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    input_type TEXT NOT NULL,
    output_type TEXT NOT NULL,
    options_json TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL,
    input_duration_sec REAL,
    processing_ms INTEGER,
    error TEXT,
    created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_users_last_seen ON users(last_seen);
CREATE INDEX IF NOT EXISTS idx_jobs_user_created ON jobs(user_id, created_at);
CREATE TABLE IF NOT EXISTS cache (
    key TEXT PRIMARY KEY,
    file_id TEXT NOT NULL,
    created_at INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS pending (
    key TEXT PRIMARY KEY,
    data_json TEXT NOT NULL,
    age_sec REAL NOT NULL
);
"""


@dataclass(frozen=True)
class UserRow:
    id: int
    language: str | None
    banned: bool
    ban_notified: bool


class Database:
    def __init__(self, conn: aiosqlite.Connection) -> None:
        self.conn = conn

    @classmethod
    async def open(cls, path: str) -> "Database":
        if path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        conn = await aiosqlite.connect(path)
        await conn.executescript(SCHEMA)
        await conn.commit()
        return cls(conn)

    async def close(self) -> None:
        await self.conn.close()

    async def migrate_json(self, path: str | Path) -> int:
        """Import the legacy Pyrogram user_languages.json once, then rename it so it isn't re-imported."""
        path = Path(path)
        if not path.exists():
            return 0
        data: dict[str, str] = json.loads(path.read_text(encoding="utf-8") or "{}")
        now = int(time.time())
        rows = [(int(uid), lang, now, now) for uid, lang in data.items() if uid.lstrip("-").isdigit()]
        await self.conn.executemany(
            "INSERT INTO users (id, language, first_seen, last_seen) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(id) DO UPDATE SET language = COALESCE(users.language, excluded.language)",
            rows,
        )
        await self.conn.commit()
        path.rename(path.with_name(path.name + ".migrated"))
        log.info("Migrated %d users from %s", len(rows), path)
        return len(rows)

    async def touch_user(self, user_id: int) -> UserRow:
        """Upsert the user, update last_seen and clear blocked_bot (they just talked to us)."""
        now = int(time.time())
        async with self.conn.execute(
            "INSERT INTO users (id, first_seen, last_seen) VALUES (?, ?, ?) "
            "ON CONFLICT(id) DO UPDATE SET last_seen = excluded.last_seen, blocked_bot = 0 "
            "RETURNING id, language, banned, ban_notified",
            (user_id, now, now),
        ) as cur:
            row = await cur.fetchone()
        await self.conn.commit()
        assert row is not None
        return UserRow(row[0], row[1], bool(row[2]), bool(row[3]))

    async def get_language(self, user_id: int) -> str | None:
        async with self.conn.execute("SELECT language FROM users WHERE id = ?", (user_id,)) as cur:
            row = await cur.fetchone()
        return row[0] if row else None

    async def set_language(self, user_id: int, lang: str) -> None:
        await self.conn.execute("UPDATE users SET language = ? WHERE id = ?", (lang, user_id))
        await self.conn.commit()

    async def set_banned(self, user_id: int, banned: bool) -> None:
        now = int(time.time())
        await self.conn.execute(
            "INSERT INTO users (id, first_seen, last_seen, banned) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(id) DO UPDATE SET banned = excluded.banned, ban_notified = 0",
            (user_id, now, now, int(banned)),
        )
        await self.conn.commit()

    async def mark_ban_notified(self, user_id: int) -> None:
        await self.conn.execute("UPDATE users SET ban_notified = 1 WHERE id = ?", (user_id,))
        await self.conn.commit()

    async def set_blocked(self, user_id: int) -> None:
        await self.conn.execute("UPDATE users SET blocked_bot = 1 WHERE id = ?", (user_id,))
        await self.conn.commit()

    async def broadcast_targets(self) -> list[int]:
        async with self.conn.execute("SELECT id FROM users WHERE banned = 0 AND blocked_bot = 0") as cur:
            return [r[0] for r in await cur.fetchall()]

    async def add_job(
        self,
        user_id: int,
        input_type: str,
        output_type: str,
        options: dict[str, object],
        status: str,
        input_duration_sec: float | None,
        processing_ms: int,
        error: str | None = None,
    ) -> None:
        await self.conn.execute(
            "INSERT INTO jobs (user_id, input_type, output_type, options_json, status, input_duration_sec, "
            "processing_ms, error, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (user_id, input_type, output_type, json.dumps(options), status, input_duration_sec,
             processing_ms, error, int(time.time())),
        )
        await self.conn.commit()

    async def _scalar(self, sql: str, *args: object) -> int:
        async with self.conn.execute(sql, args) as cur:
            row = await cur.fetchone()
        return int(row[0]) if row and row[0] is not None else 0

    async def _pairs(self, sql: str) -> list[tuple[str, int]]:
        async with self.conn.execute(sql) as cur:
            return [(str(r[0]), int(r[1])) for r in await cur.fetchall()]

    async def stats(self) -> dict[str, object]:
        now = int(time.time())
        return {
            "users": await self._scalar("SELECT COUNT(*) FROM users"),
            "active_day": await self._scalar("SELECT COUNT(*) FROM users WHERE last_seen >= ?", now - 86400),
            "active_week": await self._scalar("SELECT COUNT(*) FROM users WHERE last_seen >= ?", now - 7 * 86400),
            "banned": await self._scalar("SELECT COUNT(*) FROM users WHERE banned = 1"),
            "jobs": await self._scalar("SELECT COUNT(*) FROM jobs"),
            "failed": await self._scalar("SELECT COUNT(*) FROM jobs WHERE status = 'failed'"),
            "by_output": await self._pairs(
                "SELECT output_type, COUNT(*) FROM jobs GROUP BY output_type ORDER BY 2 DESC"),
            "by_language": await self._pairs(
                "SELECT COALESCE(language, '-'), COUNT(*) FROM users GROUP BY 1 ORDER BY 2 DESC"),
        }

    async def jobs_since(self, user_id: int, since: int) -> int:
        """Conversions a user started since `since` (cache hits are free and not counted)."""
        return await self._scalar(
            "SELECT COUNT(*) FROM jobs WHERE user_id = ? AND created_at >= ? AND status != 'cached'", user_id, since)

    async def cache_get(self, key: str) -> str | None:
        async with self.conn.execute("SELECT file_id FROM cache WHERE key = ?", (key,)) as cur:
            row = await cur.fetchone()
        return row[0] if row else None

    async def cache_put(self, key: str, file_id: str) -> None:
        await self.conn.execute("INSERT OR REPLACE INTO cache (key, file_id, created_at) VALUES (?, ?, ?)",
                                (key, file_id, int(time.time())))
        await self.conn.commit()

    async def cache_delete(self, key: str) -> None:
        await self.conn.execute("DELETE FROM cache WHERE key = ?", (key,))
        await self.conn.commit()

    async def save_pending(self, items: list[tuple[str, str, float]]) -> None:
        """Replace the stored pending menus with (key, json, age_sec) rows."""
        await self.conn.execute("DELETE FROM pending")
        await self.conn.executemany("INSERT INTO pending (key, data_json, age_sec) VALUES (?, ?, ?)", items)
        await self.conn.commit()

    async def take_pending(self) -> list[tuple[str, str, float]]:
        """Return the stored pending menus and clear them."""
        async with self.conn.execute("SELECT key, data_json, age_sec FROM pending") as cur:
            rows = [(r[0], r[1], float(r[2])) for r in await cur.fetchall()]
        await self.conn.execute("DELETE FROM pending")
        await self.conn.commit()
        return rows

    async def backup(self, path: str | Path) -> None:
        """Consistent copy of the whole database (safe while the bot is running)."""
        target = await aiosqlite.connect(str(path))
        try:
            await self.conn.backup(target)
        finally:
            await target.close()
