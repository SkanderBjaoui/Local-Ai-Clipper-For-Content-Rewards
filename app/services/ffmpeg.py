"""Thin, shell-free FFmpeg runner (argument lists only; handles Windows paths with spaces)."""
from __future__ import annotations

import subprocess
import sys
from collections import deque
from pathlib import Path
from typing import Callable, Sequence

from app.config import get_settings


class FFmpegError(RuntimeError):
    pass


def ffmpeg_bin() -> str:
    return get_settings().ffmpeg_path


def ffmpeg_dir() -> str | None:
    """Directory for yt-dlp's ffmpeg_location, when FFMPEG_PATH is an explicit path."""
    p = Path(get_settings().ffmpeg_path)
    return str(p.parent) if p.is_absolute() or len(p.parts) > 1 else None


def run_ffmpeg(args: Sequence[str | Path], *, cwd: Path | None = None, duration: float | None = None,
               progress_cb: Callable[[float], None] | None = None) -> None:
    cmd = [ffmpeg_bin(), "-y", "-hide_banner", "-loglevel", "error", "-progress", "pipe:1", "-nostats",
           *[str(a) for a in args]]
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    try:
        proc = subprocess.Popen(cmd, cwd=str(cwd) if cwd else None, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                text=True, encoding="utf-8", errors="replace", creationflags=flags)
    except FileNotFoundError as exc:
        raise FFmpegError("FFmpeg was not found. Install it (winget install Gyan.FFmpeg) or set FFMPEG_PATH in .env.") from exc
    tail: deque[str] = deque(maxlen=25)
    assert proc.stdout is not None
    for line in proc.stdout:
        line = line.strip()
        if line.startswith(("out_time_us=", "out_time_ms=")) and duration and progress_cb:
            try:
                t = int(line.split("=", 1)[1]) / 1_000_000
                progress_cb(min(1.0, max(0.0, t / duration)))
            except ValueError:
                pass
        elif "=" not in line or line.startswith(("error", "Error")):
            tail.append(line)
    if proc.wait() != 0:
        raise FFmpegError("FFmpeg failed: " + " | ".join(tail)[-800:])


def probe_media(path: Path) -> tuple[float, bool]:
    """(duration in seconds, has a video stream) of a media file, via `ffmpeg -i` (no ffprobe needed)."""
    import re
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    try:
        proc = subprocess.run([ffmpeg_bin(), "-hide_banner", "-i", str(path)], capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=60, creationflags=flags)
    except FileNotFoundError as exc:
        raise FFmpegError("FFmpeg was not found. Install it (winget install Gyan.FFmpeg) or set FFMPEG_PATH in .env.") from exc
    except subprocess.TimeoutExpired as exc:
        raise FFmpegError("Could not read the video file (timed out).") from exc
    out = proc.stderr or ""
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", out)
    duration = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3)) if m else 0.0
    return duration, bool(re.search(r"Stream #\S+.*: Video:", out))
