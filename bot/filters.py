from __future__ import annotations

from collections.abc import Collection

from aiogram.filters import BaseFilter
from aiogram.types import CallbackQuery, Message


class AdminFilter(BaseFilter):
    """Passes only for users in ADMIN_IDS; everyone else falls through (silently ignored)."""

    def __init__(self, admin_ids: Collection[int]) -> None:
        self.admin_ids = frozenset(admin_ids)

    async def __call__(self, event: Message | CallbackQuery) -> bool:
        return event.from_user is not None and event.from_user.id in self.admin_ids
