"""Job bookkeeping: concurrency limits, per-user locks, pending (menu) jobs with TTL."""
from __future__ import annotations

import asyncio
import secrets
import time
from dataclasses import dataclass, field
from typing import Callable

# Input kind -> outputs that make sense for it (menu order).
OUTPUTS: dict[str, tuple[str, ...]] = {
    "audio": ("voice", "mp3", "text"),
    "voice": ("mp3", "text"),
    "video": ("video_note", "voice", "mp3", "text"),
    "video_note": ("mp4", "mp3", "voice", "text"),
}
SPEEDS: tuple[float, ...] = (1.0, 1.25, 1.5, 2.0, 0.75)
PENDING_TTL = 15 * 60


def outputs_for(kind: str, stt_enabled: bool) -> tuple[str, ...]:
    return tuple(o for o in OUTPUTS.get(kind, ()) if stt_enabled or o != "text")


@dataclass
class PendingJob:
    user_id: int
    chat_id: int
    message_id: int
    file_id: str
    file_unique_id: str
    kind: str
    size: int | None
    duration: float | None
    mime: str
    file_name: str | None
    outputs: tuple[str, ...]
    normalize: bool = False
    speed_index: int = 0
    trim: tuple[float, float] | None = None
    menu_message_id: int | None = None
    created: float = field(default_factory=time.monotonic)

    @property
    def speed(self) -> float:
        return SPEEDS[self.speed_index]

    def options(self) -> dict[str, object]:
        return {"normalize": self.normalize, "speed": self.speed, "trim": list(self.trim) if self.trim else None}


class PendingStore:
    def __init__(self, ttl: float = PENDING_TTL, clock: Callable[[], float] = time.monotonic) -> None:
        self.ttl = ttl
        self.clock = clock
        self._items: dict[str, tuple[float, PendingJob]] = {}

    def put(self, job: PendingJob) -> str:
        key = secrets.token_urlsafe(6)
        while key in self._items:
            key = secrets.token_urlsafe(6)
        self._items[key] = (self.clock(), job)
        return key

    def get(self, key: str) -> PendingJob | None:
        item = self._items.get(key)
        if item is None:
            return None
        if self.clock() - item[0] > self.ttl:
            del self._items[key]
            return None
        return item[1]

    def cleanup(self) -> int:
        now = self.clock()
        expired = [k for k, (ts, _) in self._items.items() if now - ts > self.ttl]
        for k in expired:
            del self._items[k]
        return len(expired)

    def __len__(self) -> int:
        return len(self._items)


class JobManager:
    def __init__(self, max_concurrent: int) -> None:
        self.semaphore = asyncio.Semaphore(max_concurrent)
        self.pending = PendingStore()
        self._active_users: set[int] = set()

    def try_lock_user(self, user_id: int) -> bool:
        if user_id in self._active_users:
            return False
        self._active_users.add(user_id)
        return True

    def unlock_user(self, user_id: int) -> None:
        self._active_users.discard(user_id)

    async def cleanup_loop(self, interval: float = 60) -> None:
        while True:
            await asyncio.sleep(interval)
            self.pending.cleanup()
