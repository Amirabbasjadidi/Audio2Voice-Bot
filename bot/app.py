"""Bot / Dispatcher construction and startup."""
from __future__ import annotations

import asyncio
import contextlib
import html
import logging

from aiogram import Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.client.telegram import TelegramAPIServer
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import BotCommand, ErrorEvent

from . import stt
from .config import Settings, load_settings
from .db import Database
from .filters import AdminFilter
from .handlers import admin, callbacks, language, media, start
from .i18n import LANGUAGES, resolve_lang, t
from .jobs import JobManager
from .middlewares import ChannelMiddleware, ThrottlingMiddleware, UserMiddleware

log = logging.getLogger(__name__)
LEGACY_LANGUAGES_FILE = "user_languages.json"


def create_bot(settings: Settings) -> Bot:
    session = None
    if settings.is_local:
        session = AiohttpSession(api=TelegramAPIServer.from_base(settings.local_bot_api_url, is_local=True))
    return Bot(settings.bot_token, session=session, default=DefaultBotProperties(parse_mode=ParseMode.HTML))


def build_dispatcher(settings: Settings, db: Database, jobs: JobManager | None = None) -> Dispatcher:
    dp = Dispatcher(storage=MemoryStorage())
    dp["settings"] = settings
    dp["db"] = db
    dp["jobs"] = jobs or JobManager(settings.max_concurrent_jobs)
    dp["stt_enabled"] = stt.enabled(settings)

    dp.message.filter(F.chat.type == "private")
    dp.message.outer_middleware(ThrottlingMiddleware())
    for observer in (dp.message, dp.callback_query):
        observer.outer_middleware(UserMiddleware())

    is_admin = AdminFilter(settings.admin_ids)
    admin.router.message.filter(is_admin)
    admin.router.callback_query.filter(is_admin)
    media.router.message.middleware(ChannelMiddleware())

    # Order matters: the trim FSM handler (callbacks) must see text before anything else.
    dp.include_routers(admin.router, start.router, language.router, callbacks.router, media.router)
    dp.errors.register(on_error)
    return dp


async def on_error(event: ErrorEvent, bot: Bot, db: Database, settings: Settings) -> bool:
    log.exception("Unhandled error while processing update %s", event.update.update_id, exc_info=event.exception)
    upd = event.update
    target = upd.message or (upd.callback_query.message if upd.callback_query else None)
    user = upd.message.from_user if upd.message else (upd.callback_query.from_user if upd.callback_query else None)
    if target is None or user is None:
        return True
    lang = resolve_lang(await db.get_language(user.id), user.language_code)
    text = t(lang, "error_conversion")
    if settings.send_error_message:
        text += "\n" + t(lang, "error_details", error=html.escape(f"{type(event.exception).__name__}: {event.exception}"))
    with contextlib.suppress(Exception):
        await bot.send_message(target.chat.id, text)
    return True


async def set_commands(bot: Bot) -> None:
    def commands(lang: str) -> list[BotCommand]:
        return [BotCommand(command=c, description=t(lang, f"cmd_{c}")) for c in ("start", "lang", "cancel")]

    await bot.set_my_commands(commands("en"))
    for code in LANGUAGES:
        await bot.set_my_commands(commands(code), language_code=code)


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    settings = load_settings()
    log.info("Bot API: %s, max input %s MB, max upload %s MB",
             settings.local_bot_api_url or "api.telegram.org", settings.max_file_size_mb, settings.max_upload_mb)
    db = await Database.open(settings.db_path)
    await db.migrate_json(LEGACY_LANGUAGES_FILE)
    bot = create_bot(settings)
    jobs = JobManager(settings.max_concurrent_jobs)
    dp = build_dispatcher(settings, db, jobs)
    cleanup = asyncio.create_task(jobs.cleanup_loop())
    try:
        await set_commands(bot)
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        cleanup.cancel()
        await db.close()
        await bot.session.close()


def run() -> None:
    asyncio.run(main())
