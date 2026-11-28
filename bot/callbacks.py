"""Callback data factories."""
from __future__ import annotations

from aiogram.filters.callback_data import CallbackData


class LangCB(CallbackData, prefix="lang"):
    code: str


class MembershipCB(CallbackData, prefix="member"):
    pass


class MenuCB(CallbackData, prefix="m"):
    action: str  # out | norm | speed | trim | close
    job: str
    value: str = ""


class BroadcastCB(CallbackData, prefix="bc"):
    action: str  # go | cancel
    key: str
