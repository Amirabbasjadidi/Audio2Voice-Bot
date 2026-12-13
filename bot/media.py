"""Async ffmpeg / ffprobe wrappers and the conversion recipes."""
from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger(__name__)

VIDEO_NOTE_SIZE = 384
VIDEO_NOTE_MAX_SEC = 60
LOUDNORM = "loudnorm=I=-16:TP=-1.5:LRA=11"

# Which stream each output needs from the input.
NEEDS_VIDEO = {"video_note", "mp4", "gif"}
EXTENSIONS = {"voice": ".ogg", "mp3": ".mp3", "video_note": ".mp4", "mp4": ".mp4", "text": ".wav",
              "m4a": ".m4a", "wav": ".wav", "flac": ".flac", "gif": ".mp4"}
GIF_MAX_WIDTH = 480


class MediaError(Exception):
    """ffmpeg/ffprobe failed (non-zero exit)."""


@dataclass(frozen=True)
class Probe:
    duration: float | None
    has_audio: bool
    has_video: bool
    width: int | None = None
    height: int | None = None


@dataclass(frozen=True)
class Edit:
    normalize: bool = False
    speed: float = 1.0
    trim: tuple[float, float] | None = None


async def run(*args: str) -> str:
    """Run a command, return stdout; raise MediaError with the stderr tail on failure."""
    proc = await asyncio.create_subprocess_exec(
        *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
    )
    out, err = await proc.communicate()
    if proc.returncode != 0:
        tail = err.decode(errors="replace").strip()[-1500:]
        raise MediaError(f"{Path(args[0]).name} exited with {proc.returncode}: {tail}")
    return out.decode(errors="replace")


async def probe(path: str | Path, ffprobe: str = "ffprobe") -> Probe:
    raw = await run(
        ffprobe, "-v", "error",
        "-show_entries", "format=duration:stream=codec_type,width,height,duration:stream_disposition=attached_pic",
        "-of", "json", str(path),
    )
    data = json.loads(raw or "{}")
    streams = data.get("streams", [])
    video = [s for s in streams if s.get("codec_type") == "video" and not s.get("disposition", {}).get("attached_pic")]
    audio = [s for s in streams if s.get("codec_type") == "audio"]
    duration: float | None = None
    for candidate in [data.get("format", {}).get("duration")] + [s.get("duration") for s in streams]:
        try:
            duration = float(candidate)
            break
        except (TypeError, ValueError):
            continue
    v = video[0] if video else {}
    return Probe(duration, bool(audio), bool(video), v.get("width"), v.get("height"))


def _audio_filter(edit: Edit) -> list[str]:
    filters = []
    if edit.speed != 1.0:
        filters.append(f"atempo={edit.speed:g}")
    if edit.normalize:
        filters += [LOUDNORM, "aresample=48000"]  # loudnorm upsamples to 192 kHz internally
    return ["-af", ",".join(filters)] if filters else []


def build_args(
    output: str, src: str | Path, dst: str | Path, edit: Edit, has_audio: bool = True, ffmpeg: str = "ffmpeg"
) -> list[str]:
    args = [ffmpeg, "-hide_banner", "-y"]
    if edit.trim:
        start, end = edit.trim
        args += ["-ss", f"{start:.3f}", "-t", f"{end - start:.3f}"]
    args += ["-i", str(src)]
    afilter = _audio_filter(edit) if has_audio else []
    setpts = [f"setpts=PTS/{edit.speed:g}"] if edit.speed != 1.0 else []

    if output == "voice":
        args += ["-vn", "-map", "0:a:0", "-map_metadata", "-1", "-ac", "1", "-ar", "48000",
                 "-c:a", "libopus", "-b:a", "64k", *afilter]
    elif output == "mp3":
        args += ["-vn", "-map", "0:a:0", "-c:a", "libmp3lame", "-b:a", "192k", *afilter]
    elif output == "m4a":
        args += ["-vn", "-map", "0:a:0", "-c:a", "aac", "-b:a", "192k", *afilter, "-movflags", "+faststart"]
    elif output == "wav":
        args += ["-vn", "-map", "0:a:0", "-c:a", "pcm_s16le", *afilter]
    elif output == "flac":
        args += ["-vn", "-map", "0:a:0", "-c:a", "flac", *afilter]
    elif output == "text":
        args += ["-vn", "-map", "0:a:0", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", *afilter]
    elif output == "video_note":
        s = VIDEO_NOTE_SIZE
        vf = setpts + [f"scale={s}:{s}:force_original_aspect_ratio=increase", f"crop={s}:{s}", "setsar=1"]
        args += ["-map", "0:v:0", "-map", "0:a:0?", "-t", str(VIDEO_NOTE_MAX_SEC), "-vf", ",".join(vf),
                 "-c:v", "libx264", "-preset", "fast", "-b:v", "600k", "-pix_fmt", "yuv420p",
                 "-c:a", "aac", "-b:a", "96k", *afilter, "-movflags", "+faststart"]
    elif output == "mp4":
        vf = setpts + ["scale=trunc(iw/2)*2:trunc(ih/2)*2"]  # libx264 needs even dimensions
        args += ["-map", "0:v:0", "-map", "0:a:0?", "-vf", ",".join(vf),
                 "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", *afilter, "-movflags", "+faststart"]
    elif output == "gif":
        # Telegram "GIFs" are silent H.264 MP4s: smaller and smoother than a real .gif
        vf = setpts + [f"scale='min({GIF_MAX_WIDTH},trunc(iw/2)*2)':-2"]
        args += ["-map", "0:v:0", "-an", "-vf", ",".join(vf), "-c:v", "libx264", "-preset", "fast",
                 "-pix_fmt", "yuv420p", "-movflags", "+faststart"]
    else:
        raise ValueError(f"unknown output {output!r}")
    return args + [str(dst)]


async def convert(
    output: str, src: str | Path, dst: str | Path, edit: Edit, info: Probe, ffmpeg: str = "ffmpeg"
) -> None:
    await run(*build_args(output, src, dst, edit, has_audio=info.has_audio, ffmpeg=ffmpeg))


def input_supports(output: str, info: Probe) -> bool:
    return info.has_video if output in NEEDS_VIDEO else info.has_audio


def output_duration(info: Probe, edit: Edit) -> float | None:
    """Expected duration after trim + speed (before the video-note 60 s cap)."""
    if edit.trim:
        length = edit.trim[1] - edit.trim[0]
    elif info.duration is not None:
        length = info.duration
    else:
        return None
    return length / edit.speed
