"""Incoming files: validate, then show the output-choice menu (no download yet)."""
from __future__ import annotations

import mimetypes
from dataclasses import dataclass

from aiogram import F, Router
from aiogram.enums import ChatType
from aiogram.filters import Command
from aiogram.types import Message

from ..config import Settings
from ..i18n import t
from ..jobs import JobManager, PendingJob, outputs_for
from ..keyboards import menu_kb
from ..utils import looks_like_range, parse_trim_range

router = Router(name="media")


@dataclass(frozen=True)
class Incoming:
    kind: str
    file_id: str
    file_unique_id: str
    size: int | None
    duration: float | None
    mime: str
    file_name: str | None


def detect(message: Message) -> Incoming | None:
    """Classify a message into audio / voice / video / video_note, or None if unsupported."""
    if message.voice:
        v = message.voice
        return Incoming("voice", v.file_id, v.file_unique_id, v.file_size, v.duration, v.mime_type or "audio/ogg", None)
    if message.audio:
        a = message.audio
        return Incoming("audio", a.file_id, a.file_unique_id, a.file_size, a.duration, a.mime_type or "", a.file_name)
    if message.video:
        v = message.video
        return Incoming("video", v.file_id, v.file_unique_id, v.file_size, v.duration, v.mime_type or "", v.file_name)
    if message.video_note:
        n = message.video_note
        return Incoming("video_note", n.file_id, n.file_unique_id, n.file_size, n.duration, "video/mp4", None)
    if message.document:
        d = message.document
        mime = d.mime_type or ""
        if not mime.startswith(("audio/", "video/")):
            # Some clients send media as application/octet-stream; fall back to the extension.
            mime = mimetypes.guess_type(d.file_name or "")[0] or mime
        if mime.startswith("audio/") or mime == "application/ogg":
            kind = "audio"
        elif mime.startswith("video/"):
            kind = "video"
        else:
            return None
        return Incoming(kind, d.file_id, d.file_unique_id, d.file_size, None, mime, d.file_name)
    return None


@router.message(Command("convert"))
async def cmd_convert(message: Message, lang: str, settings: Settings, jobs: JobManager, stt_enabled: bool) -> None:
    """Groups (and private chats): reply to someone's audio/video with /convert to get the menu."""
    source = message.reply_to_message
    if source is None or detect(source) is None:
        await message.reply(t(lang, "convert_usage"))
        return
    # Reply to the command, not the file: the menu and results belong to whoever asked.
    await _offer(message, source, lang, settings, jobs, stt_enabled)


@router.message(F.chat.type == ChatType.PRIVATE, F.voice | F.audio | F.video | F.video_note | F.document)
async def on_media(message: Message, lang: str, settings: Settings, jobs: JobManager, stt_enabled: bool) -> None:
    await _offer(message, message, lang, settings, jobs, stt_enabled)


async def _offer(
    message: Message, source: Message, lang: str, settings: Settings, jobs: JobManager, stt_enabled: bool
) -> None:
    """Validate `source` and reply to `message` with the output menu."""
    assert message.from_user is not None  # guaranteed by UserMiddleware
    item = detect(source)
    if item is None:
        await message.reply(t(lang, "invalid_file"))
        return
    if item.size is not None and item.size > settings.max_file_size_mb * 1024 * 1024:
        await message.reply(t(lang, "file_too_large", limit=settings.max_file_size_mb))
        return

    job = PendingJob(
        user_id=message.from_user.id, chat_id=message.chat.id, message_id=message.message_id,
        file_id=item.file_id, file_unique_id=item.file_unique_id, kind=item.kind, size=item.size,
        duration=float(item.duration) if item.duration else None, mime=item.mime, file_name=item.file_name,
        outputs=outputs_for(item.kind, stt_enabled),
    )
    if looks_like_range(source.caption):
        job.trim = parse_trim_range(source.caption or "", job.duration)
        if job.trim is None:
            await message.reply(t(lang, "trim_invalid"))

    job_id = jobs.pending.put(job)
    menu = await message.reply(t(lang, "choose_output"), reply_markup=menu_kb(lang, job_id, job))
    job.menu_message_id = menu.message_id
