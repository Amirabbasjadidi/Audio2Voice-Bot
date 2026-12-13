"""Menu buttons (outputs + editing toggles), trim FSM, /cancel and the membership re-check."""
from __future__ import annotations

import time

from aiogram import Bot, F, Router
from aiogram.enums import ChatType
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, ForceReply, Message, ReplyParameters

from ..callbacks import MembershipCB, MenuCB
from ..config import Settings
from ..db import Database
from ..i18n import t
from ..jobs import SPEEDS, JobManager
from ..keyboards import menu_kb
from ..middlewares import is_member
from ..pipeline import run_job
from ..utils import fmt_range, fmt_ts, parse_trim_range

router = Router(name="callbacks")


class TrimState(StatesGroup):
    waiting = State()


@router.callback_query(MembershipCB.filter())
async def on_check_membership(query: CallbackQuery, bot: Bot, lang: str, settings: Settings) -> None:
    if not await is_member(bot, settings.channel_username, query.from_user.id):
        await query.answer(t(lang, "not_member"), show_alert=True)
        return
    await query.answer()
    if query.message is not None:
        try:
            await bot.delete_message(query.message.chat.id, query.message.message_id)
        except TelegramBadRequest:
            pass
        await bot.send_message(query.message.chat.id, t(lang, "join_message"))


@router.callback_query(MenuCB.filter())
async def on_menu(
    query: CallbackQuery, callback_data: MenuCB, bot: Bot, lang: str, state: FSMContext,
    db: Database, settings: Settings, jobs: JobManager,
) -> None:
    job_id = callback_data.job
    job = jobs.pending.get(job_id)
    if job is None:
        await query.answer(t(lang, "expired"), show_alert=True)
        if query.message is not None:
            try:
                await bot.edit_message_reply_markup(
                    chat_id=query.message.chat.id, message_id=query.message.message_id, reply_markup=None)
            except TelegramBadRequest:
                pass
        return
    if query.from_user.id != job.user_id:
        await query.answer(t(lang, "not_yours"), show_alert=True)
        return

    action = callback_data.action
    if action in {"norm", "speed"} or (action == "trim" and job.trim):
        if action == "norm":
            job.normalize = not job.normalize
        elif action == "speed":
            job.speed_index = (job.speed_index + 1) % len(SPEEDS)
        else:
            job.trim = None  # pressing an active trim button removes the trim
        await query.answer()
        if query.message is not None:
            try:
                await bot.edit_message_reply_markup(chat_id=query.message.chat.id,
                                                    message_id=query.message.message_id,
                                                    reply_markup=menu_kb(lang, job_id, job))
            except TelegramBadRequest:
                pass
    elif action == "trim":
        await state.set_state(TrimState.waiting)
        await state.update_data(job=job_id)
        await query.answer()
        duration = fmt_ts(job.duration) if job.duration else "?"
        in_group = query.message is not None and query.message.chat.type != ChatType.PRIVATE
        # In groups the bot only sees replies to its own messages (privacy mode), so ask for one.
        await bot.send_message(
            job.chat_id, t(lang, "trim_prompt", duration=duration),
            reply_parameters=ReplyParameters(message_id=job.message_id, allow_sending_without_reply=True)
            if in_group else None,
            reply_markup=ForceReply(selective=True) if in_group else None,
        )
    elif action == "close":
        await query.answer()
        try:
            await bot.delete_message(job.chat_id, job.menu_message_id or 0)
        except TelegramBadRequest:
            pass
    elif action == "out" and callback_data.value in job.outputs:
        if (settings.daily_limit and job.user_id not in settings.admin_ids
                and await db.jobs_since(job.user_id, int(time.time()) - 86400) >= settings.daily_limit
                and await db.cache_get(job.cache_key(callback_data.value)) is None):
            await query.answer(t(lang, "quota_reached", limit=settings.daily_limit), show_alert=True)
            return
        if not jobs.try_lock_user(job.user_id):
            await query.answer(t(lang, "busy"), show_alert=True)
            return
        await query.answer()
        try:
            await run_job(bot, db, settings, jobs, job, callback_data.value, lang)
        finally:
            jobs.unlock_user(job.user_id)
    else:
        await query.answer()


@router.message(Command("cancel"))
async def cmd_cancel(message: Message, state: FSMContext, lang: str) -> None:
    if message.chat.type != ChatType.PRIVATE and await state.get_state() is None:
        return  # in groups, stay quiet unless this user is actually in the middle of a trim
    await state.clear()
    await message.answer(t(lang, "cancelled"))


@router.message(TrimState.waiting, F.text)
async def on_trim_range(message: Message, bot: Bot, state: FSMContext, lang: str, jobs: JobManager) -> None:
    data = await state.get_data()
    job_id: str = data.get("job", "")
    job = jobs.pending.get(job_id)
    if job is None:
        await state.clear()
        await message.answer(t(lang, "expired"))
        return
    rng = parse_trim_range(message.text or "", job.duration)
    if rng is None:
        await message.answer(t(lang, "trim_invalid"))
        return
    job.trim = rng
    await state.clear()
    if job.menu_message_id:
        try:
            await bot.edit_message_reply_markup(chat_id=job.chat_id, message_id=job.menu_message_id,
                                                reply_markup=menu_kb(lang, job_id, job))
        except TelegramBadRequest:
            pass
    await message.answer(t(lang, "trim_set", range=fmt_range(rng)))
