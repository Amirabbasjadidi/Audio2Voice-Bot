"""Admin commands. The AdminFilter is attached to this router in app.build_dispatcher."""
from __future__ import annotations

import asyncio
import logging
import secrets
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from aiogram import Bot, Router
from aiogram.exceptions import TelegramAPIError, TelegramForbiddenError, TelegramRetryAfter
from aiogram.filters import Command, CommandObject
from aiogram.types import CallbackQuery, FSInputFile, Message

from ..callbacks import BroadcastCB
from ..config import Settings
from ..db import Database
from ..i18n import t
from ..keyboards import broadcast_kb
from ..utils import safe_edit

log = logging.getLogger(__name__)
router = Router(name="admin")

BROADCAST_DELAY = 0.05  # ~20 messages per second
_pending: dict[str, tuple[int, int]] = {}
_tasks: set[asyncio.Task[None]] = set()


def _lines(pairs: list[tuple[str, int]]) -> str:
    return "\n".join(f"  {k}: {v}" for k, v in pairs) or "  —"


@router.message(Command("stats"))
async def cmd_stats(message: Message, db: Database, lang: str) -> None:
    s = await db.stats()
    await message.answer(t(
        lang, "admin_stats",
        users=s["users"], active_day=s["active_day"], active_week=s["active_week"], banned=s["banned"],
        jobs=s["jobs"], failed=s["failed"],
        by_output=_lines(s["by_output"]),  # type: ignore[arg-type]
        by_language=_lines(s["by_language"]),  # type: ignore[arg-type]
    ))


@router.message(Command("broadcast"))
async def cmd_broadcast(message: Message, db: Database, lang: str) -> None:
    if message.reply_to_message is None:
        await message.answer(t(lang, "broadcast_usage"))
        return
    key = secrets.token_urlsafe(6)
    _pending[key] = (message.chat.id, message.reply_to_message.message_id)
    count = len(await db.broadcast_targets())
    await message.answer(t(lang, "broadcast_confirm", count=count), reply_markup=broadcast_kb(lang, key))


@router.callback_query(BroadcastCB.filter())
async def on_broadcast(query: CallbackQuery, callback_data: BroadcastCB, bot: Bot, db: Database, lang: str) -> None:
    source = _pending.pop(callback_data.key, None)
    await query.answer()
    if query.message is None or not hasattr(query.message, "edit_text"):
        return
    status: Message = query.message  # type: ignore[assignment]
    if callback_data.action != "go" or source is None:
        await safe_edit(status, t(lang, "cancelled" if source else "expired"))
        return
    task = asyncio.create_task(_broadcast(bot, db, status, source, lang))
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)


async def _broadcast(bot: Bot, db: Database, status: Message, source: tuple[int, int], lang: str) -> None:
    targets = await db.broadcast_targets()
    sent = failed = blocked = 0
    await safe_edit(status, t(lang, "broadcast_progress", done=0, total=len(targets)))
    try:
        for i, user_id in enumerate(targets, 1):
            while True:
                try:
                    await bot.copy_message(user_id, source[0], source[1])
                    sent += 1
                except TelegramRetryAfter as e:
                    await asyncio.sleep(e.retry_after)
                    continue
                except TelegramForbiddenError:
                    await db.set_blocked(user_id)
                    blocked += 1
                except TelegramAPIError as e:
                    log.info("Broadcast to %s failed: %s", user_id, e)
                    failed += 1
                break
            if i % 25 == 0:
                await safe_edit(status, t(lang, "broadcast_progress", done=i, total=len(targets)))
            await asyncio.sleep(BROADCAST_DELAY)
    except Exception:
        log.exception("Broadcast crashed")
    await safe_edit(status, t(lang, "broadcast_done", sent=sent, failed=failed, blocked=blocked))


async def _set_ban(message: Message, command: CommandObject, db: Database, lang: str, banned: bool) -> None:
    arg = (command.args or "").strip()
    if not arg.lstrip("-").isdigit():
        await message.answer(t(lang, "ban_usage"))
        return
    await db.set_banned(int(arg), banned)
    await message.answer(t(lang, "user_banned" if banned else "user_unbanned", user_id=int(arg)))


@router.message(Command("ban"))
async def cmd_ban(message: Message, command: CommandObject, db: Database, lang: str) -> None:
    await _set_ban(message, command, db, lang, True)


@router.message(Command("unban"))
async def cmd_unban(message: Message, command: CommandObject, db: Database, lang: str) -> None:
    await _set_ban(message, command, db, lang, False)


async def send_backup(bot: Bot, db: Database, chat_id: int, lang: str) -> None:
    stamp = datetime.now().strftime("%Y-%m-%d_%H-%M")
    with TemporaryDirectory(prefix="a2v_backup_") as tmp:
        path = Path(tmp) / f"bot_{stamp}.db"
        await db.backup(path)
        await bot.send_document(chat_id, FSInputFile(path), caption=t(lang, "backup_caption", date=stamp))


@router.message(Command("backup"))
async def cmd_backup(message: Message, bot: Bot, db: Database, lang: str) -> None:
    await send_backup(bot, db, message.chat.id, lang)


async def backup_loop(bot: Bot, db: Database, settings: Settings) -> None:
    """Every BACKUP_HOURS, send a copy of the database to each admin."""
    while True:
        await asyncio.sleep(settings.backup_hours * 3600)
        for admin_id in settings.admin_ids:
            try:
                await send_backup(bot, db, admin_id, await db.get_language(admin_id) or "en")
            except Exception:
                log.exception("Scheduled backup to admin %s failed", admin_id)
