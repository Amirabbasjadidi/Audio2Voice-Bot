"""Small helpers: trim-range parsing, time formatting, text splitting, safe message edits."""
from __future__ import annotations

import asyncio
import html
import logging
import re

from aiogram.exceptions import TelegramBadRequest, TelegramRetryAfter
from aiogram.types import InlineKeyboardMarkup, Message

log = logging.getLogger(__name__)

_TIME = r"\d+(?::\d{1,2}){0,2}(?:\.\d+)?"
RANGE_RE = re.compile(rf"\s*({_TIME})\s*[-–—]\s*({_TIME})\s*")
MESSAGE_LIMIT = 4000  # Telegram allows 4096; keep a margin


def parse_time(value: str) -> float:
    """'75' -> 75, '01:15' -> 75, '1:02:03.5' -> 3723.5. Raises ValueError for 1:75."""
    parts = value.split(":")
    seconds = float(parts[-1])
    if len(parts) > 1 and seconds >= 60:
        raise ValueError(value)
    for i, p in enumerate(reversed(parts[:-1]), start=1):
        if i == 1 and len(parts) == 3 and int(p) >= 60:
            raise ValueError(value)
        seconds += int(p) * 60**i
    return seconds


def looks_like_range(text: str | None) -> bool:
    return bool(text and RANGE_RE.fullmatch(text))


def parse_trim_range(text: str, duration: float | None = None) -> tuple[float, float] | None:
    """Parse 'start-end'; None if malformed, empty, or outside `duration`. End is clamped to duration."""
    m = RANGE_RE.fullmatch(text or "")
    if not m:
        return None
    try:
        start, end = parse_time(m.group(1)), parse_time(m.group(2))
    except ValueError:
        return None
    if duration is not None:
        if start >= duration:
            return None
        end = min(end, duration)
    if end <= start:
        return None
    return start, end


def fmt_ts(seconds: float) -> str:
    s = int(round(seconds))
    h, rem = divmod(s, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def fmt_range(rng: tuple[float, float]) -> str:
    return f"{fmt_ts(rng[0])}-{fmt_ts(rng[1])}"


def split_text(text: str, limit: int = MESSAGE_LIMIT) -> list[str]:
    """HTML-escape and split into chunks whose escaped length is <= limit, preferring word boundaries."""
    chunks: list[str] = []
    current = ""
    for word in re.split(r"(\s+)", text):
        piece = html.escape(word)
        while len(piece) > limit:  # one huge "word": hard split without cutting an entity
            cut = limit
            amp = piece.rfind("&", 0, cut)
            if amp != -1 and ";" not in piece[amp:cut]:
                cut = amp
            if current:
                chunks.append(current)
                current = ""
            chunks.append(piece[:cut])
            piece = piece[cut:]
        if len(current) + len(piece) > limit:
            chunks.append(current)
            current = piece.lstrip()
        else:
            current += piece
    if current.strip():
        chunks.append(current)
    return [c for c in (c.strip() for c in chunks) if c]


async def safe_edit(message: Message, text: str, reply_markup: InlineKeyboardMarkup | None = None) -> None:
    """Edit a status message, ignoring 'not modified' and waiting out flood limits once."""
    for _ in range(2):
        try:
            await message.edit_text(text, reply_markup=reply_markup)
            return
        except TelegramRetryAfter as e:
            await asyncio.sleep(e.retry_after)
        except TelegramBadRequest as e:
            if "message is not modified" not in str(e):
                log.warning("Could not edit message: %s", e)
            return
