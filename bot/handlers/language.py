from __future__ import annotations

from aiogram import Bot, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command
from aiogram.types import CallbackQuery, Message

from ..callbacks import LangCB
from ..config import Settings
from ..db import Database
from ..i18n import LANGUAGES, t
from ..keyboards import language_kb

router = Router(name="language")


@router.message(Command("lang"))
async def cmd_lang(message: Message, lang: str) -> None:
    await message.answer(t(lang, "choose_language"), reply_markup=language_kb())


@router.callback_query(LangCB.filter())
async def on_language(
    query: CallbackQuery, callback_data: LangCB, bot: Bot, db: Database, settings: Settings
) -> None:
    code = callback_data.code if callback_data.code in LANGUAGES else "en"
    await db.set_language(query.from_user.id, code)
    await query.answer()
    if query.message is not None:
        try:
            await bot.delete_message(query.message.chat.id, query.message.message_id)
        except TelegramBadRequest:
            pass
        await bot.send_message(query.message.chat.id, t(code, "start", limit=settings.max_file_size_mb))
