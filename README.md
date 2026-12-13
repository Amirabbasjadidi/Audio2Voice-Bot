<div align="center">

# 🎙️ Audio2Voice Bot

**Convert any audio or video on Telegram: voice messages, round video notes, MP3, GIF, text and more.**

[![tests](https://github.com/Amirabbasjadidi/Audio2Voice-Bot/actions/workflows/tests.yml/badge.svg)](https://github.com/Amirabbasjadidi/Audio2Voice-Bot/actions/workflows/tests.yml)
![Python](https://img.shields.io/badge/python-3.11%2B-3776AB?logo=python&logoColor=white)
![aiogram](https://img.shields.io/badge/aiogram-3-2CA5E0?logo=telegram&logoColor=white)
![FFmpeg](https://img.shields.io/badge/FFmpeg-required-007808?logo=ffmpeg&logoColor=white)
![Docker](https://img.shields.io/badge/docker-ready-2496ED?logo=docker&logoColor=white)
[![License: GPL v3](https://img.shields.io/badge/license-GPLv3-blue.svg)](LICENSE)

⭐ **If this project is useful to you, please star it on GitHub. It really helps!**

[Features](#-features) · [Quick start](#-quick-start) · [Configuration](#%EF%B8%8F-configuration) · [Commands](#-commands) · [Deployment](#-deployment) · [Development](#-development)

</div>

---

## ✨ Features

**Send a file, pick what you want back.** The bot shows a menu that only offers outputs that make sense for the file you sent:

| You send | You can get |
|---|---|
| 🎵 Audio file | 🎤 Voice · 🎵 MP3 · 📝 Text · M4A · WAV · FLAC |
| 🎤 Voice message | 🎵 MP3 · 📝 Text · M4A · WAV · FLAC |
| 🎬 Video | ⭕ Video note · 🎤 Voice · 🎵 MP3 · 🎞 GIF · 📝 Text · M4A · WAV · FLAC |
| ⭕ Video note | 🎬 MP4 · 🎵 MP3 · 🎤 Voice · 🎞 GIF · 📝 Text · M4A · WAV · FLAC |

**Edit before converting**, right from the same menu:

- 🔊 **Normalize volume** (EBU R128 `loudnorm`)
- ⏩ **Speed**: 1x → 1.25x → 1.5x → 2x → 0.75x
- ✂️ **Trim**: press the button and send a range like `00:30-01:15` or `30-75`, or write the range in the file's caption

**And everything around it:**

| | |
|---|---|
| 📝 **Speech to text** | Optional, with [faster-whisper]. The language is detected automatically. |
| 👥 **Works in groups** | Reply to anyone's audio or video with `/convert`. The menu and the result belong to whoever asked. |
| ⚡ **Instant repeats** | A result is remembered by Telegram file id. The same file with the same settings comes back instantly, for anyone, without converting again. |
| 🚦 **Fair queue** | A limited number of conversions run at once, one per user. Waiting users see their place in the queue. |
| 📊 **Daily limit** | Optional cap on conversions per user per day. Admins are exempt and cached results are free. |
| 🌍 **18 languages** | English, Persian, Spanish, Russian, Chinese, Arabic, German, Italian, Turkish, French, Japanese, Korean, Hindi, Portuguese, Hungarian, Romanian, Dutch, Swedish |
| 🛡️ **Admin tools** | Statistics, broadcast, ban/unban, database backups (on demand or scheduled) |
| 📢 **Forced join** | Optionally require users to join a channel first |
| 📦 **Big files** | Up to 2000 MB with a local Bot API server |
| 🔁 **Survives restarts** | Open menus keep working after a restart or redeploy |
| 🌐 **Polling or webhook** | Long polling by default, or webhook mode with a `/health` endpoint |
| 🐳 **Docker** | One `docker compose up` and you're running |

> The translations were made with AI. If you're fluent in one of these languages and spot a mistake, please send a fix.

### Supported input formats

Voice messages, audio, videos, video notes, and files sent as documents with an `audio/*` or `video/*` type: mp3, ogg, opus, wav, m4a, aac, flac, mp4, mkv, mov, webm and more. Files sent as `application/octet-stream` are recognized by their extension. Every file is checked with `ffprobe` after download, and the bot says so if it has no audio (for audio outputs) or no video (for video outputs).

### Output details

- **Video notes** are 384×384 (scaled and center-cropped) and at most 60 seconds long. Longer videos are cut and the bot tells you.
- **GIFs** are sent the way Telegram stores them: a silent H.264 MP4, at most 480 px wide.
- **MP3 and M4A** keep the original file name as the track title. **WAV and FLAC** are sent as files, so nothing gets recompressed.

---

## 🚀 Quick start

### With Docker (recommended)

```bash
git clone https://github.com/Amirabbasjadidi/Audio2Voice-Bot.git
cd Audio2Voice-Bot
cp .env.example .env        # then set BOT_TOKEN
docker compose up -d --build
```

The database lives in the `bot-data` volume. To include speech to text, build with `INSTALL_STT=true docker compose up -d --build`.

### Without Docker

1. Install **Python 3.11+** and **FFmpeg** (`ffmpeg` and `ffprobe`):
   - Windows: download from [ffmpeg.org](https://ffmpeg.org/download.html), extract it, and add the `bin` folder to `PATH` (or set `FFMPEG_PATH` / `FFPROBE_PATH`)
   - macOS: `brew install ffmpeg`
   - Debian/Ubuntu: `sudo apt install ffmpeg`
2. Install the dependencies:
   ```bash
   pip install -r requirements.txt
   ```
3. Copy `.env.example` to `.env` and set at least `BOT_TOKEN` (from [@BotFather](https://t.me/BotFather)).
4. Run it:
   ```bash
   python __Main__.py      # or: python -m bot
   ```

> **Upgrading from the old Pyrogram version?** Leave `user_languages.json` next to `__Main__.py`. On the first run its languages are imported into SQLite and the file is renamed to `user_languages.json.migrated`.

### Using it in groups

1. Add the bot to the group.
2. Reply to an audio file, voice message, video or video note with `/convert`.
3. Pick an output from the menu. Only the person who sent `/convert` can use the buttons.

The bot ignores every other message in the group, so it works with Telegram's default privacy mode. When you trim in a group, reply to the bot's prompt with the range.

---

## ⚙️ Configuration

Everything is set in `.env`. Only `BOT_TOKEN` is required.

<details open>
<summary><b>Basics</b></summary>

| Variable | Default | Description |
|---|---|---|
| `BOT_TOKEN` | **required** | Bot token from @BotFather |
| `FFMPEG_PATH`, `FFPROBE_PATH` | `ffmpeg`, `ffprobe` | Paths to the binaries if they aren't on `PATH` |
| `ADMIN_IDS` | empty | Comma-separated Telegram user ids allowed to use admin commands |
| `DB_PATH` | `bot.db` | SQLite file (`/data/bot.db` in Docker) |
| `SEND_ERROR_MESSAGE` | `false` | Add technical error details to error messages (for debugging) |

</details>

<details open>
<summary><b>Limits</b></summary>

| Variable | Default | Description |
|---|---|---|
| `MAX_FILE_SIZE_MB` | 20 / 2000 | Max input size. Capped at 20 without a local server and 2000 with one. |
| `MAX_CONCURRENT_JOBS` | `3` | Conversions running at the same time |
| `DAILY_LIMIT` | empty | Max conversions per user in 24 hours. Empty means unlimited. Admins are exempt and cached results don't count. |
| `CHANNEL_USERNAME` | empty | Forced join, e.g. `@my_channel`. The bot must be an admin there. If the check fails (bot not an admin, wrong name), the error is logged and users are let through. |

</details>

<details>
<summary><b>Speech to text</b></summary>

| Variable | Default | Description |
|---|---|---|
| `WHISPER_ENABLED` | `false` | Show the Text output |
| `WHISPER_MODEL` | `small` | `tiny`, `base`, `small`, `medium`, `large-v3`, ... |
| `WHISPER_DEVICE` | `cpu` | `cpu` or `cuda` |
| `WHISPER_COMPUTE_TYPE` | `int8` | e.g. `int8` on CPU, `float16` on CUDA |

Install it with `pip install -r requirements-stt.txt`. The model is downloaded and loaded the first time someone asks for text, and only once. Transcription counts toward `MAX_CONCURRENT_JOBS`. Long transcripts are split into messages and also sent as a `.txt` file. If Whisper is disabled or not installed, the Text button is hidden.

</details>

<details>
<summary><b>Large files, webhook and backups</b></summary>

| Variable | Default | Description |
|---|---|---|
| `LOCAL_BOT_API_URL` | empty | URL of a local Bot API server, e.g. `http://localhost:8081`. Empty means the public API. |
| `TELEGRAM_API_ID`, `TELEGRAM_API_HASH` | empty | From [my.telegram.org](https://my.telegram.org/apps). Only the local Bot API server needs them. |
| `WEBHOOK_URL` | empty | Public HTTPS base URL, e.g. `https://bot.example.com`. Empty means long polling. |
| `WEBHOOK_PORT` | `8080` | Port the webhook server listens on |
| `WEBHOOK_SECRET` | random | Secret Telegram must send with every update. Generated on each start if empty. |
| `BACKUP_HOURS` | empty | Send a copy of the database to every admin every N hours |

</details>

---

## 🤖 Commands

| Command | Who | What it does |
|---|---|---|
| `/start` | everyone | Welcome message (language picker for new users) |
| `/lang` | everyone | Change language |
| `/cancel` | everyone | Cancel entering a trim range |
| `/convert` | everyone | As a reply to an audio or video, opens the conversion menu. Mainly for groups. |
| `/stats` | admins | Users (total, active 24h/7d, per language, banned) and jobs (total, per output, failed) |
| `/broadcast` | admins | Reply to any message with `/broadcast` and confirm. It's copied to every user who isn't banned and hasn't blocked the bot, about 20 per second, with a live progress counter. |
| `/ban <id>` · `/unban <id>` | admins | A banned user sees one notice, then is ignored |
| `/backup` | admins | Sends a consistent copy of the SQLite database |

Admin commands from anyone else are silently ignored.

---

## 📦 Deployment

### File size limits

The public Bot API (`api.telegram.org`) lets bots **download at most 20 MB** and **upload at most 50 MB**. This is a Telegram limit, and no bot can get around it on the public API.

To lift it, run your own [Telegram Bot API server](https://github.com/tdlib/telegram-bot-api) in `--local` mode and set `LOCAL_BOT_API_URL`. The limit then goes up to **2000 MB** both ways. With Docker, set this in `.env`:

```env
LOCAL_BOT_API_URL=http://telegram-bot-api:8081
TELEGRAM_API_ID=...
TELEGRAM_API_HASH=...
```

and start both services:

```bash
docker compose --profile local-api up -d --build
```

The server's data directory is mounted read-only into the bot container at the same path (`/var/lib/telegram-bot-api`), so the bot can read the local file paths it gets back.

> Before you point an existing bot at a local server for the first time, call `https://api.telegram.org/bot<TOKEN>/logOut` once. Telegram needs this to move the bot off the public servers.

### Webhook mode

Long polling needs nothing but outbound internet. If you'd rather receive updates by webhook (for example on a platform that expects an HTTP service), set `WEBHOOK_URL` to the public HTTPS address of the bot. The bot then:

- registers `WEBHOOK_URL/webhook` with Telegram and listens on `WEBHOOK_PORT`
- rejects any request that doesn't carry the secret token
- answers `GET /health` with `ok`, for uptime checks and load balancers

Telegram only delivers to HTTPS, so put a reverse proxy (Caddy, nginx, Traefik, or your platform's router) in front of the port. In `docker-compose.yml`, uncomment the `ports` section of the `bot` service.

### Backups

All users and statistics are in one SQLite file. Admins can get a copy at any time with `/backup`, or set `BACKUP_HOURS=24` to receive one automatically every day.

---

## 🛠 Development

```bash
pip install -r requirements-dev.txt
python -m pytest                      # unit tests + an end-to-end test with a fake Telegram API (needs ffmpeg)
python scripts/check_translations.py  # every language has the same keys and {placeholders} as en.json
python scripts/test_media.py          # runs every ffmpeg conversion path and checks the results
```

GitHub Actions runs the tests and the translation check on every push and pull request.

<details>
<summary><b>Project layout</b></summary>

```
__Main__.py            entrypoint (python __Main__.py)
bot/
  app.py               Bot/Dispatcher setup, error handler, commands, polling/webhook, main()
  config.py            settings from .env
  db.py                SQLite: users, jobs, result cache, saved menus, backups
  i18n.py              t(lang, key, **kwargs) with English fallback
  locales/*.json       translations (en.json is the source of truth)
  media.py             async ffmpeg/ffprobe wrappers and conversion recipes
  pipeline.py          one job: cache → download → probe → convert → upload, with a status message
  jobs.py              concurrency slots and queue position, per-user lock, pending menus with a 15-minute TTL
  stt.py               optional faster-whisper
  keyboards.py, callbacks.py, filters.py, utils.py
  middlewares/         throttling, user tracking + language + ban, channel membership
  handlers/            start, language, media (/convert), callbacks (menu, trim), admin
```

</details>

To add or change a text, edit `bot/locales/en.json` and the same key in every other language file, then run `scripts/check_translations.py`.

---

## 🐞 Bug reports

If you find a bug and can fix it, pull requests are welcome. Otherwise, please report it through one of the contact methods on my [website](https://amirabbasjadidi.ir/).

## 📄 License

Licensed under the GPLv3. See [LICENSE](LICENSE) for details.

[faster-whisper]: https://github.com/SYSTRAN/faster-whisper
