# Audio2Voice Bot

**Please star this project on GitHub to support me! Your support helps me maintain and improve this project.**

A Telegram bot built with [aiogram 3](https://docs.aiogram.dev/) that converts audio and video using FFmpeg:
audio files to voice messages, videos to round video notes, video notes back to MP4, anything to MP3, and
(optionally) speech to text with Whisper.

## Features

- **Output menu.** Send a file and the bot asks what you want to get:

  | You send | You can get |
  |---|---|
  | Audio file | Voice message, MP3, Text |
  | Voice message | MP3, Text |
  | Video / video file | Video note, Voice message, MP3 (extracted audio), Text |
  | Video note | Normal video (MP4), MP3, Voice message, Text |

- **Editing options** on the same menu, applied before converting:
  - 🔊 normalize volume (EBU R128 `loudnorm`)
  - ⏩ speed: 1x → 1.25x → 1.5x → 2x → 0.75x
  - ✂️ trim: press the button and send a range like `00:30-01:15` or `30-75` (seconds), or write the range in the file's caption. Press the trim button again to remove it.
- **Speech to text** (optional) with [faster-whisper]; the language is detected automatically.
- **18 languages**: English, Persian, Spanish, Russian, Chinese, Arabic, German, Italian, Turkish, French, Japanese, Korean, Hindi, Portuguese, Hungarian, Romanian, Dutch, Swedish.
  > The translations were made with AI. If you're fluent in one of these languages and see a mistake, please send a fix.
- **Optional forced channel join** before using the bot.
- **Admin panel**: statistics, broadcast, ban/unban.
- **Local Bot API server support** for files up to 2000 MB.
- Concurrency limit (default 3 conversions at once), one conversion per user at a time, SQLite storage, Docker support.

Video notes are made 384×384 (scaled and center-cropped) and are at most 60 seconds long. Longer videos are cut, and the bot tells you when that happens.

## Supported formats

Voice messages, audio messages, videos, video notes, and files sent as documents with an `audio/*` or `video/*`
type, for example mp3, ogg, opus, wav, m4a, aac, flac, mp4, mkv, mov and webm. Files sent as
`application/octet-stream` are recognized by their extension. Every file is checked with `ffprobe` after
download: if it has no audio stream (for audio outputs) or no video stream (for video outputs), the bot says so.

## File size limits

The public Bot API (`api.telegram.org`) lets bots **download files of at most 20 MB** and **upload at most 50 MB**.
This is a Telegram limit and no bot code can get around it on the public API.

To lift it, run your own [Telegram Bot API server](https://github.com/tdlib/telegram-bot-api) in `--local`
mode and set `LOCAL_BOT_API_URL`. The limit then goes up to **2000 MB** both ways (set `MAX_FILE_SIZE_MB` to
lower it). In local mode `getFile` returns a path on the server's disk, and the bot reads that file directly,
so the bot must be able to read the server's working directory (the provided `docker-compose.yml` mounts it
for you).

> Before you point an existing bot at a local server for the first time, call
> `https://api.telegram.org/bot<TOKEN>/logOut` once. Telegram needs this to move the bot off the public servers.

## Setup (without Docker)

1. Install Python 3.11+ and FFmpeg (`ffmpeg` and `ffprobe`):
   - Windows: download it from [ffmpeg.org](https://ffmpeg.org/download.html), extract it, and add the `bin` folder to `PATH` (or set `FFMPEG_PATH` / `FFPROBE_PATH`).
   - macOS: `brew install ffmpeg`
   - Debian/Ubuntu: `sudo apt install ffmpeg`
2. Install the dependencies:

   ```bash
   pip install -r requirements.txt
   ```

3. Copy `.env.example` to `.env` and set at least `BOT_TOKEN` (from [@BotFather](https://t.me/BotFather)).
4. Run the bot:

   ```bash
   python __Main__.py
   ```

   (`python -m bot` works too.)

If you are upgrading from the old Pyrogram version, leave `user_languages.json` next to `__Main__.py`. On the first run its languages are imported into SQLite and the file is renamed to `user_languages.json.migrated`.

## Configuration (`.env`)

| Variable | Default | Description |
|---|---|---|
| `BOT_TOKEN` | **required** | Bot token from @BotFather. The bot won't start without it. |
| `LOCAL_BOT_API_URL` | empty | URL of a local Bot API server, e.g. `http://localhost:8081`. Empty means the public API. |
| `TELEGRAM_API_ID`, `TELEGRAM_API_HASH` | empty | From [my.telegram.org](https://my.telegram.org/apps). Only the local Bot API server needs them, not the bot. |
| `FFMPEG_PATH`, `FFPROBE_PATH` | `ffmpeg`, `ffprobe` | Paths to the binaries if they aren't on `PATH`. |
| `CHANNEL_USERNAME` | empty | Forced join, e.g. `@my_channel`. Empty disables it. The bot must be an admin of the channel. If the check fails (bot not an admin, wrong name), the error is logged and users are let through. |
| `MAX_FILE_SIZE_MB` | 20 / 2000 | Max input size. Capped at 20 without a local server and at 2000 with one. |
| `MAX_CONCURRENT_JOBS` | `3` | Conversions running at the same time. |
| `SEND_ERROR_MESSAGE` | `false` | Add technical error details to error messages (for debugging). |
| `ADMIN_IDS` | empty | Comma-separated Telegram user ids allowed to use the admin commands. |
| `DB_PATH` | `bot.db` | SQLite file (`/data/bot.db` in Docker). |
| `WHISPER_ENABLED` | `false` | Turn on the Text output. |
| `WHISPER_MODEL` | `small` | faster-whisper model: `tiny`, `base`, `small`, `medium`, `large-v3`, ... |
| `WHISPER_DEVICE` | `cpu` | `cpu` or `cuda`. |
| `WHISPER_COMPUTE_TYPE` | `int8` | e.g. `int8` on CPU, `float16` on CUDA. |

## Speech to text (optional)

```bash
pip install -r requirements-stt.txt
```

Then set `WHISPER_ENABLED=true`. The model is downloaded and loaded the first time someone asks for text,
and only once. Transcription runs in a worker thread and counts toward `MAX_CONCURRENT_JOBS`. Results are
sent as messages under 4096 characters each. Very long transcripts are also sent as a `.txt` file. If
Whisper is disabled or not installed, the Text button is hidden.

## Docker

```bash
cp .env.example .env   # then edit it
docker compose up -d --build
```

The database is stored in the `bot-data` volume (`/data`). To include speech to text, build with
`INSTALL_STT=true docker compose up -d --build`.

**With the local Bot API server (files up to 2000 MB):** in `.env` set

```
LOCAL_BOT_API_URL=http://telegram-bot-api:8081
TELEGRAM_API_ID=...
TELEGRAM_API_HASH=...
```

and start both services:

```bash
docker compose --profile local-api up -d --build
```

The server's data directory is mounted read-only into the bot container at the same path
(`/var/lib/telegram-bot-api`), so the bot can read the local file paths it gets back.

## Commands

| Command | Who | Description |
|---|---|---|
| `/start` | everyone | Welcome message (language picker for new users) |
| `/lang` | everyone | Change language |
| `/cancel` | everyone | Cancel entering a trim range |
| `/stats` | admins | Users (total, active 24h/7d, per language, banned), jobs (total, per output, failed) |
| `/broadcast` | admins | Reply to any message with `/broadcast` and confirm. The message is copied to every user who isn't banned and hasn't blocked the bot, about 20 per second, with a live progress counter. Users who blocked the bot are marked and skipped next time. |
| `/ban <user_id>`, `/unban <user_id>` | admins | A banned user sees one notice, then is ignored. |

Admin commands from anyone else are silently ignored. The bot only works in private chats.

## Development

```bash
pip install -r requirements-dev.txt
python -m pytest                      # unit tests + an end-to-end test with a fake Telegram API (needs ffmpeg)
python scripts/check_translations.py  # every language has the same keys and {placeholders} as en.json
python scripts/test_media.py          # runs every ffmpeg conversion path and checks the results
```

Project layout:

```
__Main__.py            entrypoint (python __Main__.py)
bot/
  app.py               Bot/Dispatcher setup, error handler, bot commands, main()
  config.py            settings from .env
  db.py                SQLite (users, jobs, stats)
  i18n.py              t(lang, key, **kwargs) with English fallback
  locales/*.json       translations (en.json is the source of truth)
  media.py             async ffmpeg/ffprobe wrappers and conversion recipes
  pipeline.py          one job: download → probe → convert → upload, with a status message
  jobs.py              concurrency limits, per-user lock, pending jobs with a 15-minute TTL
  stt.py               optional faster-whisper
  keyboards.py, callbacks.py, filters.py, utils.py
  middlewares/         throttling, user tracking + language + ban, channel membership
  handlers/            start, language, media, callbacks (menu, trim), admin
```

To add or change a text, edit `bot/locales/en.json` and the same key in every other language file, then run
`scripts/check_translations.py`.

## Bug reporting

If you find a bug and can fix it yourself, feel free to send a pull request. Otherwise, please report it through one of the contact methods on my [website](https://amirabbasjadidi.ir/).

## License

This project is licensed under the GPLv3 License. See the [LICENSE](LICENSE) file for details.

[faster-whisper]: https://github.com/SYSTRAN/faster-whisper
