"""Settings loaded from environment variables / .env."""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass

from dotenv import load_dotenv

log = logging.getLogger(__name__)

PUBLIC_DOWNLOAD_MB = 20
PUBLIC_UPLOAD_MB = 50
LOCAL_MAX_MB = 2000


class ConfigError(SystemExit):
    pass


@dataclass(frozen=True)
class Settings:
    bot_token: str
    local_bot_api_url: str = ""
    ffmpeg_path: str = "ffmpeg"
    ffprobe_path: str = "ffprobe"
    channel_username: str = ""
    max_file_size_mb: int = PUBLIC_DOWNLOAD_MB
    max_upload_mb: int = PUBLIC_UPLOAD_MB
    max_concurrent_jobs: int = 3
    send_error_message: bool = False
    admin_ids: frozenset[int] = frozenset()
    db_path: str = "bot.db"
    whisper_enabled: bool = False
    whisper_model: str = "small"
    whisper_device: str = "cpu"
    whisper_compute_type: str = "int8"
    daily_limit: int = 0  # conversions per user per 24 h; 0 = unlimited
    backup_hours: int = 0  # send the database to admins every N hours; 0 = off
    webhook_url: str = ""  # empty = long polling
    webhook_port: int = 8080
    webhook_secret: str = ""

    @property
    def is_local(self) -> bool:
        return bool(self.local_bot_api_url)


def _bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name, "").strip().lower()
    if not raw:
        return default
    if raw in {"1", "true", "yes", "on"}:
        return True
    if raw in {"0", "false", "no", "off"}:
        return False
    raise ConfigError(f"Config error: {name} must be true/false, got {raw!r}")


def _int(name: str, default: int | None) -> int | None:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        raise ConfigError(f"Config error: {name} must be an integer, got {raw!r}") from None
    if value <= 0:
        raise ConfigError(f"Config error: {name} must be positive, got {value}")
    return value


def load_settings() -> Settings:
    load_dotenv()
    token = os.getenv("BOT_TOKEN", "").strip()
    if not token:
        raise ConfigError("Config error: BOT_TOKEN is required. Copy .env.example to .env and fill it in.")

    local_url = os.getenv("LOCAL_BOT_API_URL", "").strip()
    cap = LOCAL_MAX_MB if local_url else PUBLIC_DOWNLOAD_MB
    size = _int("MAX_FILE_SIZE_MB", None) or cap
    if size > cap:
        log.warning("MAX_FILE_SIZE_MB=%s exceeds the %s MB limit of this Bot API mode; using %s MB", size, cap, cap)
        size = cap

    try:
        admins = frozenset(int(x) for x in os.getenv("ADMIN_IDS", "").replace(" ", "").split(",") if x)
    except ValueError:
        raise ConfigError("Config error: ADMIN_IDS must be comma-separated numeric user ids") from None

    device = os.getenv("WHISPER_DEVICE", "cpu").strip() or "cpu"
    if device not in {"cpu", "cuda"}:
        raise ConfigError("Config error: WHISPER_DEVICE must be 'cpu' or 'cuda'")

    return Settings(
        bot_token=token,
        local_bot_api_url=local_url,
        ffmpeg_path=os.getenv("FFMPEG_PATH", "").strip() or "ffmpeg",
        ffprobe_path=os.getenv("FFPROBE_PATH", "").strip() or "ffprobe",
        channel_username=os.getenv("CHANNEL_USERNAME", "").strip(),
        max_file_size_mb=size,
        max_upload_mb=LOCAL_MAX_MB if local_url else PUBLIC_UPLOAD_MB,
        max_concurrent_jobs=_int("MAX_CONCURRENT_JOBS", 3) or 3,
        send_error_message=_bool("SEND_ERROR_MESSAGE"),
        admin_ids=admins,
        db_path=os.getenv("DB_PATH", "").strip() or "bot.db",
        whisper_enabled=_bool("WHISPER_ENABLED"),
        whisper_model=os.getenv("WHISPER_MODEL", "").strip() or "small",
        whisper_device=device,
        whisper_compute_type=os.getenv("WHISPER_COMPUTE_TYPE", "").strip() or "int8",
        daily_limit=_int("DAILY_LIMIT", 0) or 0,
        backup_hours=_int("BACKUP_HOURS", 0) or 0,
        webhook_url=os.getenv("WEBHOOK_URL", "").strip().rstrip("/"),
        webhook_port=_int("WEBHOOK_PORT", 8080) or 8080,
        webhook_secret=os.getenv("WEBHOOK_SECRET", "").strip(),
    )
