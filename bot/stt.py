"""Optional speech-to-text via faster-whisper (requirements-stt.txt)."""
from __future__ import annotations

import asyncio
import importlib.util
import logging
import threading
from pathlib import Path
from typing import Any

from .config import Settings

log = logging.getLogger(__name__)

_model: Any = None
_lock = threading.Lock()


def installed() -> bool:
    return importlib.util.find_spec("faster_whisper") is not None


def enabled(settings: Settings) -> bool:
    if not settings.whisper_enabled:
        return False
    if not installed():
        log.warning("WHISPER_ENABLED=true but faster-whisper is not installed; the Text output is hidden")
        return False
    return True


def _get_model(settings: Settings) -> Any:
    global _model
    with _lock:
        if _model is None:
            from faster_whisper import WhisperModel

            log.info("Loading Whisper model %s on %s (%s)", settings.whisper_model,
                     settings.whisper_device, settings.whisper_compute_type)
            _model = WhisperModel(settings.whisper_model, device=settings.whisper_device,
                                  compute_type=settings.whisper_compute_type)
        return _model


def _transcribe(path: Path, settings: Settings) -> tuple[str, str]:
    segments, info = _get_model(settings).transcribe(str(path), vad_filter=True)
    text = " ".join(s.text.strip() for s in segments).strip()
    return text, info.language


async def transcribe(path: Path, settings: Settings) -> tuple[str, str]:
    """Return (text, detected_language). Runs in a worker thread."""
    return await asyncio.to_thread(_transcribe, path, settings)
