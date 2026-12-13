from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest

from bot import i18n
from bot.filters import AdminFilter
from bot.db import Database
from bot.jobs import OUTPUTS, JobManager, PendingJob, PendingStore, outputs_for
from bot.media import Edit, build_args
from bot.utils import parse_trim_range, split_text


# --- trim-range parser -------------------------------------------------------
@pytest.mark.parametrize("text,duration,expected", [
    ("30-75", None, (30.0, 75.0)),
    ("00:30-01:15", None, (30.0, 75.0)),
    (" 0:30 - 1:15 ", 100, (30.0, 75.0)),
    ("1:00:00-1:00:30", None, (3600.0, 3630.0)),
    ("10.5-20", None, (10.5, 20.0)),
    ("30–75", None, (30.0, 75.0)),          # en dash
    ("30-500", 120, (30.0, 120.0)),         # end clamped to duration
])
def test_trim_valid(text: str, duration: float | None, expected: tuple[float, float]) -> None:
    assert parse_trim_range(text, duration) == expected


@pytest.mark.parametrize("text,duration", [
    ("75-30", None), ("30-30", None), ("abc", None), ("", None), ("30", None),
    ("00:75-01:00", None), ("1:60:00-2:00:00", None), ("130-200", 120), ("120-130", 120), ("-5-10", None),
])
def test_trim_invalid(text: str, duration: float | None) -> None:
    assert parse_trim_range(text, duration) is None


# --- pending-job TTL store ---------------------------------------------------
def _job() -> PendingJob:
    return PendingJob(1, 1, 1, "fid", "uid", "audio", 10, 5.0, "audio/mpeg", "a.mp3", OUTPUTS["audio"])


def test_pending_store_ttl() -> None:
    now = [0.0]
    store = PendingStore(ttl=900, clock=lambda: now[0])
    key = store.put(_job())
    assert len(key) <= 10 and ":" not in key
    now[0] = 899
    assert store.get(key) is not None
    now[0] = 901
    assert store.get(key) is None
    assert len(store) == 0


def test_pending_store_cleanup() -> None:
    now = [0.0]
    store = PendingStore(ttl=10, clock=lambda: now[0])
    old = store.put(_job())
    now[0] = 5
    fresh = store.put(_job())
    now[0] = 12
    assert store.cleanup() == 1
    assert store.get(old) is None and store.get(fresh) is not None


# --- i18n --------------------------------------------------------------------
def test_i18n_fallbacks(monkeypatch: pytest.MonkeyPatch) -> None:
    assert i18n.t("fa", "cancelled") != i18n.t("en", "cancelled")
    assert i18n.t("xx", "cancelled") == i18n.t("en", "cancelled")          # unknown language
    assert i18n.t(None, "cancelled") == i18n.t("en", "cancelled")
    monkeypatch.setitem(i18n.LANGUAGES, "de", {k: v for k, v in i18n.LANGUAGES["de"].items() if k != "busy"})
    assert i18n.t("de", "busy") == i18n.t("en", "busy")                      # missing key
    assert i18n.t("en", "no_such_key") == "no_such_key"
    assert "42" in i18n.t("ru", "file_too_large", limit=42)


def test_resolve_lang() -> None:
    assert i18n.resolve_lang("fa", "en") == "fa"
    assert i18n.resolve_lang(None, "pt-BR") == "pt"
    assert i18n.resolve_lang(None, "xx") == "en"
    assert i18n.resolve_lang(None, None) == "en"


def test_all_languages_loaded() -> None:
    assert len(i18n.LANGUAGES) == 18
    assert set(i18n.LANGUAGE_NAMES) == set(i18n.LANGUAGES)


# --- outputs per input type --------------------------------------------------
def test_outputs_mapping() -> None:
    files = ("m4a", "wav", "flac")
    assert outputs_for("audio", True) == ("voice", "mp3", "text", *files)
    assert outputs_for("voice", True) == ("mp3", "text", *files)
    assert outputs_for("video", True) == ("video_note", "voice", "mp3", "gif", "text", *files)
    assert outputs_for("video_note", True) == ("mp4", "mp3", "voice", "gif", "text", *files)
    assert outputs_for("video", False) == ("video_note", "voice", "mp3", "gif", *files)
    assert outputs_for("unknown", True) == ()


# --- admin filter ------------------------------------------------------------
def test_admin_filter() -> None:
    f = AdminFilter([1, 2])
    run = asyncio.run
    assert run(f(SimpleNamespace(from_user=SimpleNamespace(id=1)))) is True  # type: ignore[arg-type]
    assert run(f(SimpleNamespace(from_user=SimpleNamespace(id=3)))) is False  # type: ignore[arg-type]
    assert run(f(SimpleNamespace(from_user=None))) is False  # type: ignore[arg-type]
    assert run(AdminFilter([])(SimpleNamespace(from_user=SimpleNamespace(id=1)))) is False  # type: ignore[arg-type]


# --- misc helpers ------------------------------------------------------------
def test_split_text_escapes_and_limits() -> None:
    text = ("word <b>&amp; " * 2000).strip()
    chunks = split_text(text, limit=500)
    assert all(len(c) <= 500 for c in chunks)
    assert "<b>" not in "".join(chunks) and "&lt;b&gt;" in chunks[0]
    assert split_text("&" * 1200, limit=100)  # one giant word, never cuts inside &amp;
    assert all(c.count("&") == c.count("&amp;") for c in split_text("&" * 1200, limit=100))


def test_build_args_options() -> None:
    args = build_args("voice", "in", "out.ogg", Edit(normalize=True, speed=1.5, trim=(1, 3)))
    joined = " ".join(args)
    assert "-ss 1.000 -t 2.000 -i in" in joined
    assert "atempo=1.5,loudnorm=I=-16:TP=-1.5:LRA=11" in joined and "libopus" in joined
    vn = " ".join(build_args("video_note", "in", "o.mp4", Edit(speed=2.0)))
    assert "setpts=PTS/2" in vn and "-t 60" in vn and "crop=384:384" in vn
    assert "-af" not in build_args("video_note", "in", "o.mp4", Edit(normalize=True), has_audio=False)
    assert json.dumps(_job().options())
    assert "-an" in build_args("gif", "in", "o.mp4", Edit())
    assert "flac" in build_args("flac", "in", "o.flac", Edit()) and "pcm_s16le" in build_args("wav", "in", "o.wav", Edit())


def test_cache_key_and_pending_roundtrip() -> None:
    a, b = _job(), _job()
    assert a.cache_key("mp3") == b.cache_key("mp3") != a.cache_key("voice")
    b.trim = (1.0, 2.0)
    assert a.cache_key("mp3") != b.cache_key("mp3")

    now = [100.0]
    store = PendingStore(ttl=900, clock=lambda: now[0])
    key = store.put(b)
    now[0] = 400  # 300 s old at shutdown
    rows = store.dump()
    restored = PendingStore(ttl=900, clock=lambda: 5.0)  # new process, new monotonic clock
    restored.load(rows + [("old", a.to_json(), 901.0)])
    assert restored.get("old") is None
    job = restored.get(key)
    assert job is not None and job.trim == (1.0, 2.0) and job.outputs == b.outputs
    restored.clock = lambda: 5.0 + 601  # 300 + 601 > 900: expires on schedule
    assert restored.get(key) is None


def test_queue_position() -> None:
    async def scenario() -> None:
        jobs = JobManager(1)
        assert jobs.queue_position() == 0
        async with jobs.slot():
            assert jobs.queue_position() == 1
            waiter = asyncio.create_task(jobs.slot().__aenter__())
            await asyncio.sleep(0)
            assert jobs.waiting == 1 and jobs.queue_position() == 2
            waiter.cancel()
            await asyncio.gather(waiter, return_exceptions=True)
        assert jobs.waiting == 0 and jobs.queue_position() == 0

    asyncio.run(scenario())


def test_db_cache_pending_backup(tmp_path) -> None:  # type: ignore[no-untyped-def]
    async def scenario() -> None:
        db = await Database.open(":memory:")
        await db.cache_put("k", "f1")
        assert await db.cache_get("k") == "f1"
        await db.cache_delete("k")
        assert await db.cache_get("k") is None
        await db.save_pending([("a", "{}", 1.0)])
        assert await db.take_pending() == [("a", "{}", 1.0)]
        assert await db.take_pending() == []
        await db.add_job(1, "audio", "mp3", {}, "success", 1.0, 1)
        await db.add_job(1, "audio", "mp3", {}, "cached", 1.0, 1)
        assert await db.jobs_since(1, 0) == 1
        await db.backup(tmp_path / "copy.db")
        copy = await Database.open(str(tmp_path / "copy.db"))
        assert (await copy.stats())["jobs"] == 2
        await copy.close()
        await db.close()

    asyncio.run(scenario())


def test_webhook_app_health_and_secret() -> None:
    from aiogram import Bot, Dispatcher
    from aiohttp.test_utils import TestClient, TestServer

    from bot.app import build_webhook_app

    async def scenario() -> None:
        bot = Bot("42:TEST")
        client = TestClient(TestServer(build_webhook_app(bot, Dispatcher(), "s3cret")))
        await client.start_server()
        try:
            health = await client.get("/health")
            assert health.status == 200 and await health.text() == "ok"
            denied = await client.post("/webhook", json={"update_id": 1})
            assert denied.status == 401
            ok = await client.post("/webhook", json={"update_id": 1},
                                   headers={"X-Telegram-Bot-Api-Secret-Token": "s3cret"})
            assert ok.status == 200
        finally:
            await client.close()
            await bot.session.close()

    asyncio.run(scenario())
