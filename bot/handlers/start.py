from __future__ import annotations

from aiogram import Router
from aiogram.filters import CommandStart
from aiogram.types import Message

from ..config import Settings
from ..i18n import t
from ..keyboards import language_kb

router = Router(name="start")


@router.message(CommandStart())
async def cmd_start(message: Message, lang: str, is_new_user: bool, settings: Settings) -> None:
    if is_new_user:
        await message.answer(t(lang, "choose_language"), reply_markup=language_kb())
    else:
        await message.answer(t(lang, "start", limit=settings.max_file_size_mb))
