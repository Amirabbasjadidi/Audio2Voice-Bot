"""End-to-end check of every conversion path in bot/media.py using real ffmpeg.

Usage: python scripts/test_media.py   (needs ffmpeg/ffprobe on PATH or FFMPEG_PATH/FFPROBE_PATH)
"""
from __future__ import annotations

import asyncio
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from bot import media  # noqa: E402
from bot.media import Edit  # noqa: E402

FFMPEG = os.getenv("FFMPEG_PATH") or "ffmpeg"
FFPROBE = os.getenv("FFPROBE_PATH") or "ffprobe"
TOL = 0.5
failures: list[str] = []


async def info(path: Path) -> dict:
    return json.loads(await media.run(FFPROBE, "-v", "error", "-show_format", "-show_streams", "-of", "json", str(path)))


def stream(data: dict, kind: str) -> dict:
    return next(s for s in data["streams"] if s["codec_type"] == kind)


def check(name: str, ok: bool, detail: str = "") -> None:
    print(f"{'PASS' if ok else 'FAIL'}  {name}  {detail}")
    if not ok:
        failures.append(name)


async def convert(output: str, src: Path, out_dir: Path, edit: Edit = Edit(), tag: str = "") -> tuple[Path, dict]:
    dst = out_dir / f"{src.stem}_{output}{tag}{media.EXTENSIONS[output]}"
    await media.convert(output, src, dst, edit, await media.probe(src, FFPROBE), FFMPEG)
    return dst, await info(dst)


def duration(data: dict) -> float:
    return float(data["format"]["duration"])


async def main() -> int:
    if not (shutil.which(FFMPEG) and shutil.which(FFPROBE)):
        print("ffmpeg/ffprobe not found; skipping")
        return 0
    with tempfile.TemporaryDirectory() as tmp:
        d = Path(tmp)
        audio = d / "sine.mp3"
        video = d / "testsrc.mp4"
        await media.run(FFMPEG, "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=5", str(audio))
        await media.run(FFMPEG, "-y", "-f", "lavfi", "-i", "testsrc=size=1280x720:duration=70:rate=25",
                        "-f", "lavfi", "-i", "sine=frequency=440:duration=70",
                        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac",
                        "-shortest", str(video))

        p = await media.probe(video, FFPROBE)
        check("probe video", p.has_video and p.has_audio and abs((p.duration or 0) - 70) < 1, str(p))

        voice, v = await convert("voice", audio, d)
        a = stream(v, "audio")
        check("audio -> voice is mono opus 48 kHz",
              a["codec_name"] == "opus" and a["channels"] == 1 and a["sample_rate"] == "48000",
              f"{a['codec_name']} ch={a['channels']} sr={a['sample_rate']}")

        _, m = await convert("mp3", audio, d)
        check("audio -> mp3 valid", stream(m, "audio")["codec_name"] == "mp3" and abs(duration(m) - 5) < TOL)

        _, m = await convert("mp3", voice, d)
        check("voice -> mp3 valid", stream(m, "audio")["codec_name"] == "mp3")

        note, n = await convert("video_note", video, d)
        vs = stream(n, "video")
        check("video -> video note 384x384 <= 60 s",
              vs["width"] == 384 and vs["height"] == 384 and duration(n) <= 60 + 0.1,
              f"{vs['width']}x{vs['height']} {duration(n):.2f}s")

        _, m = await convert("mp4", note, d)
        check("video note -> mp4 valid", stream(m, "video")["codec_name"] == "h264" and duration(m) > 50)

        for src, label in ((video, "video"), (note, "video note")):
            _, m = await convert("voice", src, d)
            check(f"{label} -> voice", stream(m, "audio")["codec_name"] == "opus")
            _, m = await convert("mp3", src, d)
            check(f"{label} -> mp3", stream(m, "audio")["codec_name"] == "mp3")

        _, w = await convert("text", audio, d)
        a = stream(w, "audio")
        check("audio -> stt wav 16 kHz mono", a["sample_rate"] == "16000" and a["channels"] == 1)

        _, m = await convert("mp3", audio, d, Edit(trim=(1.0, 4.0)), "_trim")
        check("trim 1-4 s -> 3 s", abs(duration(m) - 3) < TOL, f"{duration(m):.2f}s")

        _, m = await convert("voice", audio, d, Edit(speed=2.0), "_x2")
        check("speed 2x on 5 s -> 2.5 s", abs(duration(m) - 2.5) < TOL, f"{duration(m):.2f}s")

        _, m = await convert("mp3", audio, d, Edit(speed=0.75), "_x075")
        check("speed 0.75x on 5 s -> 6.67 s", abs(duration(m) - 5 / 0.75) < TOL, f"{duration(m):.2f}s")

        _, m = await convert("video_note", video, d, Edit(speed=2.0, trim=(10.0, 70.0)), "_x2trim")
        check("video note trim 10-70 + 2x -> 30 s", abs(duration(m) - 30) < TOL, f"{duration(m):.2f}s")

        _, m = await convert("mp4", note, d, Edit(speed=1.5), "_x15")
        check("video note -> mp4 1.5x -> 40 s", abs(duration(m) - 40) < TOL, f"{duration(m):.2f}s")

        _, m = await convert("voice", audio, d, Edit(normalize=True), "_norm")
        check("loudnorm runs (voice)", stream(m, "audio")["sample_rate"] == "48000")
        _, m = await convert("mp3", video, d, Edit(normalize=True, speed=1.25), "_norm")
        check("loudnorm + speed runs (mp3 from video)", abs(duration(m) - 56) < 1, f"{duration(m):.2f}s")

        silent = d / "silent.mp4"
        await media.run(FFMPEG, "-y", "-f", "lavfi", "-i", "testsrc=size=320x240:duration=3", "-pix_fmt", "yuv420p",
                        str(silent))
        sp = await media.probe(silent, FFPROBE)
        check("video without audio: voice rejected, video note allowed",
              not media.input_supports("voice", sp) and media.input_supports("video_note", sp))
        _, m = await convert("video_note", silent, d, Edit(normalize=True), "_silent")
        check("silent video -> video note with audio filters", stream(m, "video")["width"] == 384)

        try:
            await media.run(FFMPEG, "-i", str(d / "missing.mp3"), str(d / "x.ogg"))
            check("ffmpeg failure raises MediaError", False)
        except media.MediaError:
            check("ffmpeg failure raises MediaError", True)

    print(f"\n{len(failures)} failure(s)" if failures else "\nAll media checks passed")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
