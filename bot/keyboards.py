"""Inline keyboards."""
from __future__ import annotations

from aiogram.types import InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from .callbacks import BroadcastCB, LangCB, MembershipCB, MenuCB
from .i18n import LANGUAGE_NAMES, t
from .jobs import FILE_FORMATS, PendingJob
from .utils import fmt_range


def language_kb() -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    for code, name in LANGUAGE_NAMES.items():
        kb.button(text=name, callback_data=LangCB(code=code))
    kb.adjust(2)
    return kb.as_markup()


def join_kb(lang: str, channel: str) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text=t(lang, "join_channel"), url=f"https://t.me/{channel.lstrip('@')}")
    kb.button(text=t(lang, "check_membership"), callback_data=MembershipCB())
    kb.adjust(1)
    return kb.as_markup()


def menu_kb(lang: str, job_id: str, job: PendingJob) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    main = [o for o in job.outputs if o not in FILE_FORMATS]
    formats = [o for o in job.outputs if o in FILE_FORMATS]
    for out in main + formats:
        kb.button(text=t(lang, f"out_{out}"), callback_data=MenuCB(action="out", job=job_id, value=out))
    norm = t(lang, "btn_normalize")
    kb.button(text=f"✅ {norm}" if job.normalize else norm, callback_data=MenuCB(action="norm", job=job_id))
    speed = t(lang, "btn_speed", speed=f"{job.speed:g}")
    kb.button(text=f"✅ {speed}" if job.speed != 1.0 else speed, callback_data=MenuCB(action="speed", job=job_id))
    trim = t(lang, "btn_trim_set", range=fmt_range(job.trim)) if job.trim else t(lang, "btn_trim")
    kb.button(text=f"✅ {trim}" if job.trim else trim, callback_data=MenuCB(action="trim", job=job_id))
    kb.button(text=t(lang, "btn_cancel"), callback_data=MenuCB(action="close", job=job_id))
    n = len(main)
    kb.adjust(*([2] * (n // 2) + [1] * (n % 2)), *([len(formats)] if formats else []), 1, 2, 1)
    return kb.as_markup()


def broadcast_kb(lang: str, key: str) -> InlineKeyboardMarkup:
    kb = InlineKeyboardBuilder()
    kb.button(text=t(lang, "btn_confirm"), callback_data=BroadcastCB(action="go", key=key))
    kb.button(text=t(lang, "btn_cancel"), callback_data=BroadcastCB(action="cancel", key=key))
    return kb.as_markup()
