"""Run one conversion job: download -> probe -> convert/transcribe -> upload, with a single status message."""
from __future__ import annotations

import html
import logging
import time
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from aiogram import Bot
from aiogram.enums import ChatAction
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import BufferedInputFile, FSInputFile, InputFile, Message, ReplyParameters
from aiogram.utils.chat_action import ChatActionSender

from . import media, stt
from .config import Settings
from .db import Database
from .i18n import t
from .jobs import JobManager, PendingJob
from .utils import fmt_ts, safe_edit, split_text

log = logging.getLogger(__name__)

DOWNLOAD_TIMEOUT = 900
TXT_FILE_AFTER_CHUNKS = 3
ACTIONS = {
    "voice": ChatAction.UPLOAD_VOICE,
    "video_note": ChatAction.UPLOAD_VIDEO_NOTE,
    "mp3": ChatAction.UPLOAD_DOCUMENT,
    "mp4": ChatAction.UPLOAD_VIDEO,
    "gif": ChatAction.UPLOAD_VIDEO,
    "m4a": ChatAction.UPLOAD_DOCUMENT,
    "wav": ChatAction.UPLOAD_DOCUMENT,
    "flac": ChatAction.UPLOAD_DOCUMENT,
    "text": ChatAction.TYPING,
}
DEFAULT_SUFFIX = {"voice": ".ogg", "video_note": ".mp4", "video": ".mp4", "audio": ".audio"}


class UserFacingError(Exception):
    def __init__(self, key: str, **kwargs: object) -> None:
        super().__init__(key)
        self.key = key
        self.kwargs = kwargs


async def run_job(
    bot: Bot, db: Database, settings: Settings, jobs: JobManager, job: PendingJob, output: str, lang: str
) -> None:
    started = datetime.now()
    t0 = time.monotonic()
    reply = ReplyParameters(message_id=job.message_id, allow_sending_without_reply=True)
    position = jobs.queue_position()
    status = await bot.send_message(
        job.chat_id, t(lang, "queued_pos", position=position) if position else t(lang, "downloading"),
        reply_parameters=reply,
    )
    edit = media.Edit(job.normalize, job.speed, job.trim)
    duration: float | None = job.duration
    error: str | None = None
    outcome = "success"
    trimmed_note = False
    cache_key = job.cache_key(output)
    try:
        if output != "text" and await _send_cached(bot, db, job, reply, output, cache_key):
            outcome = "cached"
            await safe_edit(status, f"{t(lang, 'success')}\n{t(lang, 'voice_sent')}")
            return
        async with jobs.slot():
            with TemporaryDirectory(prefix="a2v_") as tmp:
                workdir = Path(tmp)
                suffix = Path(job.file_name or "").suffix or DEFAULT_SUFFIX.get(job.kind, "")
                src = workdir / f"input{suffix}"
                await safe_edit(status, t(lang, "downloading"))
                async with ChatActionSender(bot=bot, chat_id=job.chat_id, action=ChatAction.TYPING):
                    try:
                        await bot.download(job.file_id, destination=src, timeout=DOWNLOAD_TIMEOUT)
                    except TelegramBadRequest as e:
                        if "too big" in str(e).lower():
                            raise UserFacingError("file_too_large", limit=settings.max_file_size_mb) from e
                        log.warning("Download failed for user %s: %s", job.user_id, e)
                        raise UserFacingError("error_download") from e
                    info = await media.probe(src, settings.ffprobe_path)
                duration = info.duration
                job.duration = job.duration or info.duration  # documents have no duration until probed
                if not media.input_supports(output, info):
                    raise UserFacingError("invalid_file")
                if edit.trim and info.duration is not None:
                    if edit.trim[0] >= info.duration:
                        raise UserFacingError("trim_invalid")
                    edit = media.Edit(edit.normalize, edit.speed, (edit.trim[0], min(edit.trim[1], info.duration)))
                if output == "video_note":
                    expected = media.output_duration(info, edit)
                    trimmed_note = expected is not None and expected > media.VIDEO_NOTE_MAX_SEC + 0.5

                await safe_edit(status, t(lang, "processing_video" if output in media.NEEDS_VIDEO else "converting"))
                dst = workdir / f"output{media.EXTENSIONS[output]}"
                async with ChatActionSender(bot=bot, chat_id=job.chat_id, action=ACTIONS[output]):
                    await media.convert(output, src, dst, edit, info, settings.ffmpeg_path)
                    if output == "text":
                        text, detected = await stt.transcribe(dst, settings)
                        if not text:
                            raise UserFacingError("stt_empty")
                    elif dst.stat().st_size > settings.max_upload_mb * 1024 * 1024:
                        raise UserFacingError("output_too_large", limit=settings.max_upload_mb)

                    await safe_edit(status, t(lang, "uploading"))
                    if output == "text":
                        await _send_text(bot, job.chat_id, reply, lang, text, detected)
                    else:
                        sent = await _send_file(bot, job, reply, output, dst, settings)
                        file_id = _file_id(sent)
                        if file_id:
                            await db.cache_put(cache_key, file_id)

        ended = datetime.now()
        lines = [
            t(lang, "success"),
            f"{t(lang, 'start_time')}: {started:%Y-%m-%d %H:%M:%S}",
            f"{t(lang, 'end_time')}: {ended:%Y-%m-%d %H:%M:%S}",
            f"{t(lang, 'total_time')}: {fmt_ts(time.monotonic() - t0)}",
        ]
        if trimmed_note:
            lines.append(t(lang, "trimmed_60"))
        lines.append(t(lang, "voice_sent"))
        await safe_edit(status, "\n".join(lines))
    except UserFacingError as e:
        error = e.key
        await safe_edit(status, t(lang, e.key, **e.kwargs))
    except Exception as e:
        log.exception("Job failed: user=%s input=%s output=%s", job.user_id, job.kind, output)
        error = f"{type(e).__name__}: {e}"[:1000]
        text = t(lang, "error_conversion")
        if settings.send_error_message:
            text += "\n" + t(lang, "error_details", error=html.escape(error))
        await safe_edit(status, text)
    finally:
        await db.add_job(
            job.user_id, job.kind, output, job.options(), "failed" if error else outcome,
            duration, int((time.monotonic() - t0) * 1000), error,
        )


async def _send_cached(
    bot: Bot, db: Database, job: PendingJob, reply: ReplyParameters, output: str, key: str
) -> bool:
    """Resend an earlier identical result by file_id. False if there is none or Telegram rejects it."""
    file_id = await db.cache_get(key)
    if file_id is None:
        return False
    try:
        await _send(bot, job, reply, output, file_id)
    except TelegramBadRequest as e:
        log.info("Cached file for %s is no longer usable (%s); converting again", key, e)
        await db.cache_delete(key)
        return False
    return True


async def _send_file(
    bot: Bot, job: PendingJob, reply: ReplyParameters, output: str, dst: Path, settings: Settings
) -> Message:
    out = await media.probe(dst, settings.ffprobe_path)
    seconds = int(round(out.duration)) if out.duration else None
    return await _send(bot, job, reply, output, dst, seconds, out.width, out.height)


async def _send(
    bot: Bot, job: PendingJob, reply: ReplyParameters, output: str, file: Path | str,
    seconds: int | None = None, width: int | None = None, height: int | None = None,
) -> Message:
    """Send a result, either a local file or a file_id from the cache."""
    stem = Path(job.file_name).stem if job.file_name else "audio"
    title = stem if job.file_name else None

    def src(filename: str | None = None) -> InputFile | str:
        return FSInputFile(file, filename=filename) if isinstance(file, Path) else file

    chat = job.chat_id
    if output == "voice":
        return await bot.send_voice(chat, src(), duration=seconds, reply_parameters=reply)
    if output in {"mp3", "m4a"}:
        return await bot.send_audio(chat, src(f"{stem}.{output}"), duration=seconds, title=title,
                                    reply_parameters=reply)
    if output in {"wav", "flac"}:
        return await bot.send_document(chat, src(f"{stem}.{output}"), reply_parameters=reply)
    if output == "video_note":
        return await bot.send_video_note(
            chat, src(), length=media.VIDEO_NOTE_SIZE,
            duration=min(seconds or 0, media.VIDEO_NOTE_MAX_SEC) or None, reply_parameters=reply,
        )
    if output == "gif":
        return await bot.send_animation(chat, src(f"{stem}.mp4"), duration=seconds, width=width, height=height,
                                        reply_parameters=reply)
    if output == "mp4":
        return await bot.send_video(chat, src("video.mp4"), duration=seconds, width=width, height=height,
                                    supports_streaming=True, reply_parameters=reply)
    raise ValueError(f"unknown output {output!r}")


def _file_id(message: Message) -> str | None:
    for attr in ("voice", "audio", "video_note", "animation", "video", "document"):
        obj = getattr(message, attr, None)
        if obj is not None:
            return obj.file_id
    return None


async def _send_text(bot: Bot, chat_id: int, reply: ReplyParameters, lang: str, text: str, detected: str) -> None:
    chunks = split_text(text)
    header = f"<b>{html.escape(t(lang, 'transcript', language=detected))}</b>\n\n"
    for i, chunk in enumerate(chunks):
        await bot.send_message(chat_id, header + chunk if i == 0 else chunk,
                               reply_parameters=reply if i == 0 else None)
    if len(chunks) > TXT_FILE_AFTER_CHUNKS:
        await bot.send_document(chat_id, BufferedInputFile(text.encode("utf-8"), filename="transcript.txt"),
                                reply_parameters=reply)
