"""End-to-end: real Dispatcher, middlewares, handlers, ffmpeg and SQLite; only the Telegram HTTP layer is faked.

The fake session runs in local Bot API mode, so downloads go through aiogram's local-file path.
"""
from __future__ import annotations

import asyncio
import dataclasses
import itertools
import json
import shutil
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any, AsyncGenerator

import pytest
from aiogram import Bot
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.base import BaseSession
from aiogram.client.telegram import TelegramAPIServer
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from aiogram.methods import TelegramMethod
from aiogram.types import Update

from bot.app import build_dispatcher
from bot.callbacks import BroadcastCB, LangCB, MenuCB
from bot.config import Settings
from bot.db import Database
from bot.handlers import admin as admin_handlers
from bot.i18n import t
from bot.middlewares import throttle

pytestmark = pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="needs ffmpeg")

ADMIN = 1000
GROUP = -100
SENT_MEDIA = {  # Send* method -> (message field, required extra fields) so results can be cached
    "SendVoice": ("voice", {"duration": 1}),
    "SendAudio": ("audio", {"duration": 1}),
    "SendDocument": ("document", {}),
    "SendVideoNote": ("video_note", {"length": 384, "duration": 1}),
    "SendVideo": ("video", {"width": 2, "height": 2, "duration": 1}),
    "SendAnimation": ("animation", {"width": 2, "height": 2, "duration": 1}),
}
CHAT_MEMBER_STATUS: dict[int, str] = {}


class FakeSession(BaseSession):
    def __init__(self, files: dict[str, Path]) -> None:
        super().__init__(api=TelegramAPIServer.from_base("http://fake", is_local=True))
        self.files = files
        self.calls: list[TelegramMethod[Any]] = []
        self.ids = itertools.count(5000)
        self.forbidden: set[int] = set()
        self.bad_channel = False

    async def close(self) -> None:
        pass

    async def stream_content(self, *args: Any, **kwargs: Any) -> AsyncGenerator[bytes, None]:
        yield b""

    def of(self, name: str) -> list[Any]:
        return [c for c in self.calls if type(c).__name__ == name]

    async def make_request(self, bot: Bot, method: TelegramMethod[Any], timeout: int | None = None) -> Any:
        self.calls.append(method)
        name = type(method).__name__
        chat_id = getattr(method, "chat_id", None)
        if chat_id in self.forbidden:
            raise TelegramForbiddenError(method=method, message="Forbidden: bot was blocked by the user")
        if name == "GetFile":
            result: Any = {"file_id": method.file_id, "file_unique_id": "u", "file_path": str(self.files[method.file_id])}
        elif name == "GetChatMember":
            if self.bad_channel:
                raise TelegramBadRequest(method=method, message="Bad Request: chat not found")
            result = {"status": CHAT_MEMBER_STATUS.get(method.user_id, "member"),
                      "user": {"id": method.user_id, "is_bot": False, "first_name": "u"}}
            if result["status"] == "kicked":
                result["until_date"] = 0
        elif name == "CopyMessage":
            result = {"message_id": next(self.ids)}
        elif name == "SendChatAction":
            result = True
        elif name.startswith("Send") or name == "EditMessageText":
            result = {"message_id": next(self.ids), "date": int(datetime.now().timestamp()),
                      "chat": {"id": chat_id or 1, "type": "private"}, "text": getattr(method, "text", None)}
            if name in SENT_MEDIA:
                field, extra = SENT_MEDIA[name]
                result[field] = {"file_id": f"sent-{field}-{next(self.ids)}", "file_unique_id": "s", **extra}
        else:
            result = True
        response = self.check_response(bot=bot, method=method, status_code=200,
                                       content=json.dumps({"ok": True, "result": result}))
        return response.result


def _ffmpeg(*args: str) -> None:
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *args], check=True)


@pytest.fixture(scope="module")
def samples(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    d = tmp_path_factory.mktemp("samples")
    _ffmpeg("-f", "lavfi", "-i", "sine=frequency=440:duration=5", str(d / "a.mp3"))
    _ffmpeg("-f", "lavfi", "-i", "testsrc=size=640x360:duration=65:rate=15", "-f", "lavfi",
            "-i", "sine=duration=65", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-shortest", str(d / "v.mp4"))
    return {"audio": d / "a.mp3", "video": d / "v.mp4", "pdf": d / "a.mp3"}


_update_ids = itertools.count(1)
_msg_ids = itertools.count(1)


def user(uid: int) -> dict[str, Any]:
    return {"id": uid, "is_bot": False, "first_name": "Test", "language_code": "en"}


def msg(uid: int, **fields: Any) -> Update:
    message = {"message_id": next(_msg_ids), "date": int(datetime.now().timestamp()),
               "chat": {"id": uid, "type": "private"}, "from": user(uid), **fields}
    return Update.model_validate({"update_id": next(_update_ids), "message": message})


def group_msg(uid: int, **fields: Any) -> Update:
    message = {"message_id": next(_msg_ids), "date": int(datetime.now().timestamp()),
               "chat": {"id": GROUP, "type": "supergroup", "title": "g"}, "from": user(uid), **fields}
    return Update.model_validate({"update_id": next(_update_ids), "message": message})


def cmd(uid: int, text: str, **fields: Any) -> Update:
    entity = [{"type": "bot_command", "offset": 0, "length": len(text.split()[0])}]
    return msg(uid, text=text, entities=entity, **fields)


def click(uid: int, data: str, message_id: int = 1, chat: dict[str, Any] | None = None) -> Update:
    chat = chat or {"id": uid, "type": "private"}
    cq = {"id": str(next(_update_ids)), "from": user(uid), "chat_instance": "x", "data": data,
          "message": {"message_id": message_id, "date": int(datetime.now().timestamp()), "chat": chat, "text": "menu"}}
    return Update.model_validate({"update_id": next(_update_ids), "callback_query": cq})


def texts(session: FakeSession) -> list[str]:
    kinds = {"SendMessage", "EditMessageText", "AnswerCallbackQuery"}
    return [c.text for c in session.calls if type(c).__name__ in kinds and c.text]


def last_menu_job(session: FakeSession) -> str:
    markup = [c for c in session.of("SendMessage") if c.reply_markup][-1].reply_markup
    data = markup.inline_keyboard[0][0].callback_data
    return MenuCB.unpack(data).job


def test_end_to_end(samples: dict[str, Path], monkeypatch: pytest.MonkeyPatch) -> None:
    ticks = itertools.count(0, 10)
    monkeypatch.setattr(throttle.time, "monotonic", lambda: float(next(ticks)))  # never throttle in tests
    asyncio.run(_scenario(samples))


async def _scenario(samples: dict[str, Path]) -> None:
    settings = Settings(bot_token="42:TEST", local_bot_api_url="http://fake", max_file_size_mb=100,
                        max_upload_mb=2000, admin_ids=frozenset({ADMIN}), channel_username="@chan")
    db = await Database.open(":memory:")
    dp = build_dispatcher(settings, db)
    session = FakeSession({"audio": samples["audio"], "video": samples["video"]})
    bot = Bot("42:TEST", session=session, default=DefaultBotProperties(parse_mode="HTML"))

    try:
        await _steps(dp, bot, session, db)
    finally:
        await db.close()


async def _steps(dp: Any, bot: Bot, session: FakeSession, db: Database) -> None:
    async def feed(update: Update) -> None:
        await dp.feed_update(bot, update)

    # /start for a new user -> language keyboard; pick Persian -> Persian welcome
    await feed(cmd(1, "/start"))
    assert texts(session)[-1] == t("en", "choose_language")
    await feed(click(1, LangCB(code="fa").pack()))
    assert await db.get_language(1) == "fa"
    assert texts(session)[-1] == t("fa", "start", limit=100)
    await feed(cmd(1, "/start"))
    assert texts(session)[-1] == t("fa", "start", limit=100)

    # audio document -> menu (no Text button: STT disabled), toggle normalize, convert to voice
    await feed(msg(1, document={"file_id": "audio", "file_unique_id": "a", "file_name": "song.mp3",
                                "mime_type": "audio/mpeg", "file_size": 1000}))
    job = last_menu_job(session)
    menu = [c for c in session.of("SendMessage") if c.reply_markup][-1].reply_markup
    labels = [b.text for row in menu.inline_keyboard for b in row]
    assert t("fa", "out_voice") in labels and t("fa", "out_mp3") in labels and t("fa", "out_text") not in labels
    await feed(click(1, MenuCB(action="norm", job=job).pack()))
    edited = session.of("EditMessageReplyMarkup")[-1].reply_markup
    assert any(b.text.startswith("✅") for row in edited.inline_keyboard for b in row)
    await feed(click(1, MenuCB(action="out", job=job, value="voice").pack()))
    assert len(session.of("SendVoice")) == 1 and session.of("SendVoice")[0].duration == 5
    assert session.of("SendVoice")[0].reply_parameters.message_id is not None
    assert texts(session)[-1].startswith(t("fa", "success"))

    # trim via FSM, then MP3 -> 2 s
    await feed(click(1, MenuCB(action="trim", job=job).pack()))
    assert texts(session)[-1] == t("fa", "trim_prompt", duration="00:05")
    await feed(msg(1, text="9-20"))
    assert texts(session)[-1] == t("fa", "trim_invalid")
    await feed(msg(1, text="1-3"))
    assert texts(session)[-1] == t("fa", "trim_set", range="00:01-00:03")
    await feed(click(1, MenuCB(action="out", job=job, value="mp3").pack()))
    assert session.of("SendAudio")[-1].duration == 2
    assert session.of("SendAudio")[-1].audio.filename == "song.mp3"
    assert session.of("SendAudio")[-1].title == "song"

    # same file + same options again -> resent from cache by file_id, no new conversion
    await feed(click(1, MenuCB(action="out", job=job, value="mp3").pack()))
    assert isinstance(session.of("SendAudio")[-1].audio, str) and session.of("SendAudio")[-1].audio.startswith("sent-")
    # extra file formats: FLAC comes as a document named after the source
    await feed(click(1, MenuCB(action="out", job=job, value="flac").pack()))
    assert session.of("SendDocument")[-1].document.filename == "song.flac"

    # someone else's button, expired button
    await feed(click(2, MenuCB(action="out", job=job, value="mp3").pack()))
    assert texts(session)[-1] == t("en", "not_yours")
    await feed(click(1, MenuCB(action="out", job="nope", value="mp3").pack()))
    assert texts(session)[-1] == t("fa", "expired")

    # video > 60 s -> video note, trimmed notice; caption range is applied to MP3
    await feed(msg(3, video={"file_id": "video", "file_unique_id": "v", "width": 640, "height": 360,
                             "duration": 65, "file_size": 1000}))
    vjob = last_menu_job(session)
    await feed(click(3, MenuCB(action="out", job=vjob, value="video_note").pack()))
    note = session.of("SendVideoNote")[-1]
    assert note.length == 384 and note.duration == 60
    assert t("en", "trimmed_60") in texts(session)[-1]
    await feed(msg(3, video={"file_id": "video", "file_unique_id": "v", "width": 640, "height": 360,
                             "duration": 65, "file_size": 1000}, caption="00:10-00:20"))
    await feed(click(3, MenuCB(action="out", job=last_menu_job(session), value="mp3").pack()))
    assert session.of("SendAudio")[-1].duration == 10
    await feed(click(3, MenuCB(action="out", job=last_menu_job(session), value="gif").pack()))
    gif = session.of("SendAnimation")[-1]
    assert gif.width == 480 and gif.duration == 10

    # groups: plain media is ignored, /convert without a reply explains, /convert as a reply opens the menu
    before = len(session.calls)
    await feed(group_msg(6, audio={"file_id": "audio", "file_unique_id": "a", "duration": 5}))
    assert len(session.calls) == before
    await feed(group_msg(6, text="/convert", entities=[{"type": "bot_command", "offset": 0, "length": 8}]))
    assert texts(session)[-1] == t("en", "convert_usage")
    await feed(group_msg(6, text="/convert", entities=[{"type": "bot_command", "offset": 0, "length": 8}],
                         reply_to_message={"message_id": 900, "date": 0, "chat": {"id": GROUP, "type": "supergroup"},
                                           "from": user(7), "voice": {"file_id": "audio", "file_unique_id": "a2",
                                                                      "duration": 5}}))
    gjob = last_menu_job(session)
    group_chat = {"id": GROUP, "type": "supergroup", "title": "g"}
    await feed(click(7, MenuCB(action="out", job=gjob, value="mp3").pack(), chat=group_chat))
    assert texts(session)[-1] == t("en", "not_yours")
    await feed(click(6, MenuCB(action="trim", job=gjob).pack(), chat=group_chat))
    prompt = session.of("SendMessage")[-1]
    assert prompt.chat_id == GROUP and prompt.reply_markup.force_reply
    await feed(group_msg(6, text="1-2"))
    await feed(click(6, MenuCB(action="out", job=gjob, value="m4a").pack(), chat=group_chat))
    m4a = session.of("SendAudio")[-1]
    assert m4a.chat_id == GROUP and m4a.duration == 1 and m4a.audio.filename == "audio.m4a"

    # too large, unsupported document
    await feed(msg(4, audio={"file_id": "audio", "file_unique_id": "a", "duration": 5,
                             "file_size": 101 * 1024 * 1024}))
    assert texts(session)[-1] == t("en", "file_too_large", limit=100)
    await feed(msg(4, document={"file_id": "x", "file_unique_id": "x", "file_name": "a.pdf",
                                "mime_type": "application/pdf"}))
    assert texts(session)[-1] == t("en", "invalid_file")

    # channel membership: left -> join prompt; misconfigured channel -> fail open
    CHAT_MEMBER_STATUS[5] = "left"
    await feed(msg(5, voice={"file_id": "audio", "file_unique_id": "a", "duration": 5}))
    assert texts(session)[-1] == t("en", "must_join")
    session.bad_channel = True
    await feed(msg(5, voice={"file_id": "audio", "file_unique_id": "a", "duration": 5}))
    assert texts(session)[-1] == t("en", "choose_output")
    session.bad_channel = False

    # admin: non-admin /stats ignored, admin /stats works
    before = len(session.calls)
    await feed(cmd(4, "/stats"))
    assert len(session.calls) == before
    await feed(cmd(ADMIN, "/stats"))
    assert texts(session)[-1].startswith("📊")
    assert "voice: 1" in texts(session)[-1]
    await feed(cmd(ADMIN, "/backup"))
    backup = session.of("SendDocument")[-1]
    assert backup.chat_id == ADMIN and backup.document.filename.endswith(".db")

    # ban: user gets one notice, then silence; unban restores
    await feed(cmd(ADMIN, "/ban 4"))
    await feed(cmd(4, "/start"))
    assert texts(session)[-1] == t("en", "banned")
    before = len(session.calls)
    await feed(cmd(4, "/start"))
    assert len(session.calls) == before
    await feed(cmd(ADMIN, "/unban 4"))
    await feed(cmd(4, "/lang"))
    assert texts(session)[-1] == t("en", "choose_language")

    # broadcast: user 3 has blocked the bot
    session.forbidden.add(3)
    await feed(cmd(ADMIN, "/broadcast", reply_to_message={
        "message_id": 77, "date": 0, "chat": {"id": ADMIN, "type": "private"}, "text": "news"}))
    key = BroadcastCB.unpack(session.of("SendMessage")[-1].reply_markup.inline_keyboard[0][0].callback_data).key
    await feed(click(ADMIN, BroadcastCB(action="go", key=key).pack()))
    await asyncio.gather(*admin_handlers._tasks)
    copied = {c.chat_id for c in session.of("CopyMessage")}
    assert copied == {1, 2, 3, 4, 5, 6, 7, ADMIN}
    assert texts(session)[-1] == t("en", "broadcast_done", sent=7, failed=0, blocked=1)
    assert 3 not in await db.broadcast_targets()

    stats = await db.stats()
    rows = await (await db.conn.execute("SELECT output_type, status, error FROM jobs")).fetchall()
    assert stats["jobs"] == 8 and stats["failed"] == 0, rows
    assert await db.jobs_since(1, 0) == 3  # voice, mp3, flac; the cached mp3 is free

    # daily limit (swap settings on the live dispatcher): user 1 already used 3 conversions today
    dp["settings"] = dataclasses.replace(dp["settings"], daily_limit=3)
    plain = {"file_id": "audio", "file_unique_id": "a", "duration": 5, "file_size": 1000}
    await feed(msg(ADMIN, audio=plain))
    for value in ("wav", "flac", "voice", "mp3"):  # admins are exempt
        await feed(click(ADMIN, MenuCB(action="out", job=last_menu_job(session), value=value).pack()))
        assert texts(session)[-1].startswith(t("en", "success"))
    await feed(msg(1, audio=plain))
    ljob = last_menu_job(session)
    await feed(click(1, MenuCB(action="out", job=ljob, value="m4a").pack()))
    assert texts(session)[-1] == t("fa", "quota_reached", limit=3)
    await feed(click(1, MenuCB(action="out", job=ljob, value="wav").pack()))  # admin's result is cached: free
    assert texts(session)[-1].startswith(t("fa", "success"))
