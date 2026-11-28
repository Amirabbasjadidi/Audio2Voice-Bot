"""Optional forced channel membership. Fails open when the channel is misconfigured."""
from __future__ import annotations

import logging
from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware, Bot
from aiogram.enums import ChatMemberStatus
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from aiogram.types import CallbackQuery, Message, TelegramObject, User

from ..config import Settings
from ..i18n import t
from ..keyboards import join_kb

log = logging.getLogger(__name__)


async def is_member(bot: Bot, channel: str, user_id: int) -> bool:
    if not channel:
        return True
    try:
        member = await bot.get_chat_member(channel, user_id)
    except (TelegramBadRequest, TelegramForbiddenError) as e:
        log.error("Membership check for %s failed (is the bot an admin there?): %s; letting the user through",
                  channel, e)
        return True
    return member.status not in {ChatMemberStatus.LEFT, ChatMemberStatus.KICKED}


class ChannelMiddleware(BaseMiddleware):
    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        settings: Settings = data["settings"]
        user: User | None = data.get("event_from_user")
        if user is None or await is_member(data["bot"], settings.channel_username, user.id):
            return await handler(event, data)
        lang: str = data.get("lang", "en")
        markup = join_kb(lang, settings.channel_username)
        if isinstance(event, Message):
            await event.reply(t(lang, "must_join"), reply_markup=markup)
        elif isinstance(event, CallbackQuery):
            await event.answer(t(lang, "must_join"), show_alert=True)
            if event.message is not None:
                await data["bot"].send_message(event.message.chat.id, t(lang, "must_join"), reply_markup=markup)
        return None
