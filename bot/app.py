"""Bot / Dispatcher construction and startup."""
from __future__ import annotations

import asyncio
import contextlib
import html
import logging
import secrets

from aiogram import Bot, Dispatcher, F
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.client.telegram import TelegramAPIServer
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import BotCommand, BotCommandScopeAllGroupChats, ErrorEvent
from aiogram.webhook.aiohttp_server import SimpleRequestHandler, setup_application
from aiohttp import web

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

    dp.message.outer_middleware(ThrottlingMiddleware())
    for observer in (dp.message, dp.callback_query):
        observer.middleware(UserMiddleware())  # inner: only for updates a handler accepted
    for private_only in (admin.router, start.router, language.router):
        private_only.message.filter(F.chat.type == "private")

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

    def group_commands(lang: str) -> list[BotCommand]:
        return [BotCommand(command="convert", description=t(lang, "cmd_convert"))]

    groups = BotCommandScopeAllGroupChats()
    await bot.set_my_commands(commands("en"))
    await bot.set_my_commands(group_commands("en"), scope=groups)
    for code in LANGUAGES:
        await bot.set_my_commands(commands(code), language_code=code)
        await bot.set_my_commands(group_commands(code), scope=groups, language_code=code)


WEBHOOK_PATH = "/webhook"


async def health(_: web.Request) -> web.Response:
    return web.Response(text="ok")


def build_webhook_app(bot: Bot, dp: Dispatcher, secret: str) -> web.Application:
    app = web.Application()
    app.router.add_get("/health", health)
    SimpleRequestHandler(dispatcher=dp, bot=bot, secret_token=secret).register(app, path=WEBHOOK_PATH)
    setup_application(app, dp, bot=bot)
    return app


async def run_webhook(bot: Bot, dp: Dispatcher, settings: Settings) -> None:
    """Serve Telegram updates on WEBHOOK_PORT at /webhook, plus GET /health for uptime checks."""
    secret = settings.webhook_secret or secrets.token_urlsafe(32)  # Telegram echoes it; we reject requests without it
    app = build_webhook_app(bot, dp, secret)
    await bot.set_webhook(settings.webhook_url + WEBHOOK_PATH, secret_token=secret,
                          allowed_updates=dp.resolve_used_update_types(), drop_pending_updates=False)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", settings.webhook_port).start()
    log.info("Webhook mode: %s%s, listening on port %s", settings.webhook_url, WEBHOOK_PATH, settings.webhook_port)
    try:
        await asyncio.Event().wait()
    finally:
        await runner.cleanup()


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    settings = load_settings()
    log.info("Bot API: %s, max input %s MB, max upload %s MB",
             settings.local_bot_api_url or "api.telegram.org", settings.max_file_size_mb, settings.max_upload_mb)
    db = await Database.open(settings.db_path)
    await db.migrate_json(LEGACY_LANGUAGES_FILE)
    bot = create_bot(settings)
    jobs = JobManager(settings.max_concurrent_jobs)
    jobs.pending.load(await db.take_pending())  # menus from before a restart keep working
    dp = build_dispatcher(settings, db, jobs)
    tasks = [asyncio.create_task(jobs.cleanup_loop())]
    if settings.backup_hours and settings.admin_ids:
        tasks.append(asyncio.create_task(admin.backup_loop(bot, db, settings)))
    try:
        await set_commands(bot)
        if settings.webhook_url:
            await run_webhook(bot, dp, settings)
        else:
            await bot.delete_webhook()
            await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        for task in tasks:
            task.cancel()
        await db.save_pending(jobs.pending.dump())
        await db.close()
        await bot.session.close()


def run() -> None:
    asyncio.run(main())
