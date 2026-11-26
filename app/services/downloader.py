"""yt-dlp wrapper with strict YouTube allow-listing."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Callable
from urllib.parse import parse_qs, urlparse

from app.services.ffmpeg import ffmpeg_dir

ALLOWED_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com", "youtu.be", "www.youtu.be"}


class DownloadError(RuntimeError):
    pass


def validate_youtube_url(url: str) -> str:
    """Return a normalised URL or raise ValueError. Only youtube.com / youtu.be are accepted."""
    try:
        parsed = urlparse(url.strip())
    except ValueError as exc:
        raise ValueError("That is not a valid URL.") from exc
    host = (parsed.hostname or "").lower()
    if parsed.scheme not in ("http", "https") or host not in ALLOWED_HOSTS or parsed.username or parsed.password:
        raise ValueError("Only YouTube links (youtube.com or youtu.be) are accepted.")
    if parsed.port not in (None, 80, 443):
        raise ValueError("Only YouTube links (youtube.com or youtu.be) are accepted.")
    if host.endswith("youtu.be"):
        vid = parsed.path.strip("/").split("/")[0]
    elif parsed.path.startswith(("/shorts/", "/live/", "/embed/")):
        vid = parsed.path.split("/")[2] if len(parsed.path.split("/")) > 2 else ""
    else:
        vid = (parse_qs(parsed.query).get("v") or [""])[0]
    if not vid or not all(c.isalnum() or c in "-_" for c in vid):
        raise ValueError("Could not find a video ID in that YouTube link.")
    return f"https://www.youtube.com/watch?v={vid}"


@dataclass
class DownloadResult:
    path: Path
    title: str
    duration: float
    uploader: str | None
    language: str | None
    subtitle_path: Path | None


def download(url: str, workdir: Path, max_minutes: int, language: str | None = None,
             progress_cb: Callable[[float], None] | None = None) -> DownloadResult:
    import yt_dlp  # lazy: keeps app import light

    url = validate_youtube_url(url)
    workdir.mkdir(parents=True, exist_ok=True)

    def hook(d: dict) -> None:
        if d.get("status") == "downloading" and progress_cb:
            total = d.get("total_bytes") or d.get("total_bytes_estimate")
            if total:
                progress_cb(min(0.99, d.get("downloaded_bytes", 0) / total))

    opts: dict = {
        "format": "bv*[height<=1080]+ba/b",
        "merge_output_format": "mp4",
        "outtmpl": str(workdir / "source.%(ext)s"),
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "progress_hooks": [hook],
        "writesubtitles": True,
        "subtitleslangs": [language] if language and language != "auto" else ["en", "en.*"],
        "subtitlesformat": "vtt",
        "overwrites": True,
    }
    loc = ffmpeg_dir()
    if loc:
        opts["ffmpeg_location"] = loc

    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=False)
            if info.get("is_live") or info.get("live_status") in ("is_live", "is_upcoming"):
                raise DownloadError("Live streams are not supported.")
            duration = float(info.get("duration") or 0)
            if duration <= 0:
                raise DownloadError("Could not determine the video duration.")
            if duration > max_minutes * 60:
                raise DownloadError(f"Video is {duration / 60:.0f} min long; the limit is {max_minutes} min.")
            ydl.process_ie_result(info, download=True)
    except DownloadError:
        raise
    except yt_dlp.utils.DownloadError as exc:
        raise DownloadError(f"Download failed: {str(exc)[:300]}") from exc

    video = next((p for p in sorted(workdir.glob("source.*")) if p.suffix.lower() in (".mp4", ".mkv", ".webm")), None)
    if video is None:
        raise DownloadError("Download finished but no video file was produced.")
    subs = next(iter(sorted(workdir.glob("source.*.vtt"))), None)
    return DownloadResult(video, info.get("title") or "Untitled", duration, info.get("uploader"),
                          info.get("language"), subs)
