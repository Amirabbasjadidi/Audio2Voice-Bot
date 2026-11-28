"""Private-chat guard, user tracking (upsert/last_seen), language injection and ban check."""
from __future__ import annotations

from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware
from aiogram.enums import ChatType
from aiogram.types import CallbackQuery, Chat, Message, TelegramObject, User

from ..db import Database
from ..i18n import resolve_lang, t


class UserMiddleware(BaseMiddleware):
    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        user: User | None = data.get("event_from_user")
        chat: Chat | None = data.get("event_chat")
        if user is None or user.is_bot or (chat is not None and chat.type != ChatType.PRIVATE):
            return None
        db: Database = data["db"]
        row = await db.touch_user(user.id)
        lang = resolve_lang(row.language, user.language_code)
        if row.banned:
            if not row.ban_notified:
                await db.mark_ban_notified(user.id)
                if isinstance(event, Message):
                    await event.answer(t(lang, "banned"))
                elif isinstance(event, CallbackQuery):
                    await event.answer(t(lang, "banned"), show_alert=True)
            return None
        data["lang"] = lang
        data["is_new_user"] = row.language is None
        return await handler(event, data)
