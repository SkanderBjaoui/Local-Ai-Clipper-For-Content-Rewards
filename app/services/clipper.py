"""FFmpeg cutting + 9:16 reframing + effects, done in one encode pass."""
from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from app.services.ffmpeg import run_ffmpeg

PRE_ROLL = 0.3
POST_ROLL = 0.5
log = logging.getLogger("clipforge.clipper")
OUT_W, OUT_H = 1080, 1920


@dataclass
class RenderSpec:
    source: Path
    out_path: Path
    start: float              # snapped sentence start (pre-roll is added here)
    end: float
    video_duration: float
    ass_name: str | None = None      # file name inside workdir (cwd) - avoids Windows drive-colon escaping
    workdir: Path | None = None
    reframe: str = "blur"            # blur | face
    music: Path | None = None
    enhance: bool = True
    progress_bar: bool = True

    @property
    def cut_start(self) -> float:
        return max(0.0, self.start - PRE_ROLL)

    @property
    def cut_end(self) -> float:
        return min(self.video_duration, self.end + POST_ROLL) if self.video_duration else self.end + POST_ROLL

    @property
    def duration(self) -> float:
        return round(self.cut_end - self.cut_start, 3)


def detect_face_crop_x(source: Path, start: float, end: float, samples: int = 8) -> tuple[int, int, int] | None:
    """Haar-cascade face search. Returns (crop_x, crop_w, src_h) for a 9:16 window, or None."""
    try:
        return _detect_face_crop_x(source, start, end, samples)
    except Exception as exc:  # noqa: BLE001 - face tracking is optional; never fail the render because of it
        log.warning("Face detection unavailable (%s); using blurred background instead", exc)
        return None


def _detect_face_crop_x(source: Path, start: float, end: float, samples: int) -> tuple[int, int, int] | None:
    import cv2
    cap = cv2.VideoCapture(str(source))
    if not cap.isOpened():
        return None
    try:
        w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        crop_w = int(h * 9 / 16) // 2 * 2
        if not w or not h or crop_w >= w:
            return None
        cascade = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
        centers: list[float] = []
        for i in range(samples):
            t = start + (end - start) * (i + 0.5) / samples
            cap.set(cv2.CAP_PROP_POS_MSEC, t * 1000)
            ok, frame = cap.read()
            if not ok:
                continue
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            faces = cascade.detectMultiScale(gray, 1.1, 5, minSize=(max(40, h // 12),) * 2)
            if len(faces):
                x, _, fw, _ = max(faces, key=lambda f: f[2] * f[3])
                centers.append(x + fw / 2)
        if len(centers) < max(2, samples // 3):
            return None
        centers.sort()
        cx = centers[len(centers) // 2]
        x0 = int(min(max(0, cx - crop_w / 2), w - crop_w)) // 2 * 2
        return x0, crop_w, h
    finally:
        cap.release()


def build_filter_complex(spec: RenderSpec, face: tuple[int, int, int] | None) -> tuple[str, bool]:
    """Return (filter_complex string, has_music). Input 0 = source, 1 = progress bar, 2 = music."""
    dur = spec.duration
    parts: list[str] = []
    if face:
        x0, crop_w, h = face
        parts.append(f"[0:v]crop={crop_w}:{h}:{x0}:0,scale={OUT_W}:{OUT_H}:flags=lanczos,setsar=1[v0]")
    else:
        parts.append(
            f"[0:v]split=2[bg][fg];"
            f"[bg]scale={OUT_W}:{OUT_H}:force_original_aspect_ratio=increase,crop={OUT_W}:{OUT_H},boxblur=30:5[b];"
            f"[fg]scale={OUT_W}:-2:force_original_aspect_ratio=decrease[f];"
            f"[b][f]overlay=(W-w)/2:(H-h)/2,setsar=1[v0]"
        )
    last = "v0"
    if spec.enhance:
        parts.append(f"[{last}]eq=contrast=1.05:saturation=1.15[v1]")
        last = "v1"
    if spec.ass_name:
        parts.append(f"[{last}]ass={spec.ass_name}[v2]")
        last = "v2"
    if spec.progress_bar:
        parts.append(f"[{last}][1:v]overlay=x='-w+w*t/{dur}':y=H-h:shortest=1[v3]")
        last = "v3"
    parts.append(f"[{last}]format=yuv420p[vout]")

    has_music = spec.music is not None
    if has_music:
        fade_out_at = max(0.0, dur - 1.5)
        parts.append(
            "[0:a]asplit=2[voice][sc];"
            "[2:a]volume=0.10,afade=t=in:st=0:d=1,"
            f"afade=t=out:st={fade_out_at:.2f}:d=1.5[bgm];"   # ~ -20 dB under the voice
            "[bgm][sc]sidechaincompress=threshold=0.04:ratio=8:attack=20:release=300[ducked];"
            "[voice][ducked]amix=inputs=2:duration=first:dropout_transition=0:normalize=0[aout]"
        )
    return ";".join(parts), has_music


def render(spec: RenderSpec, progress_cb: Callable[[float], None] | None = None) -> None:
    face = None
    if spec.reframe == "face":
        face = detect_face_crop_x(spec.source, spec.cut_start, spec.cut_end)
    fc, has_music = build_filter_complex(spec, face)
    dur = spec.duration
    args: list = ["-ss", f"{spec.cut_start:.3f}", "-t", f"{dur:.3f}", "-i", spec.source]
    args += ["-f", "lavfi", "-i", f"color=c=white@0.9:s={OUT_W}x14:r=30:d={dur:.3f}"]
    if has_music:
        args += ["-stream_loop", "-1", "-i", spec.music]
    args += ["-filter_complex", fc, "-map", "[vout]"]
    args += ["-map", "[aout]"] if has_music else ["-map", "0:a:0?"]
    args += ["-r", "30", "-c:v", "libx264", "-crf", "20", "-preset", "medium", "-c:a", "aac", "-b:a", "192k",
             "-t", f"{dur:.3f}", "-movflags", "+faststart", spec.out_path]
    run_ffmpeg(args, cwd=spec.workdir, duration=dur, progress_cb=progress_cb)


def make_thumbnail(video: Path, out_jpg: Path, at: float = 0.9) -> None:
    run_ffmpeg(["-ss", f"{at:.2f}", "-i", video, "-frames:v", "1", "-q:v", "3", out_jpg])
