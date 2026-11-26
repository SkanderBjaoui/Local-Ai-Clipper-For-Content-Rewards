"""faster-whisper transcription with word timestamps and VAD."""
from __future__ import annotations

import logging
from pathlib import Path
from typing import Callable

from app.services.ffmpeg import run_ffmpeg

log = logging.getLogger("clipforge.transcriber")
_model_cache: dict[tuple[str, str], object] = {}


def extract_audio(video: Path, wav: Path) -> None:
    """16 kHz mono PCM WAV, the format Whisper expects."""
    run_ffmpeg(["-i", video, "-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", wav])


def load_wav(wav: Path):
    """Read our 16 kHz mono PCM WAV straight into a float32 array.

    Passing an array avoids faster-whisper's own PyAV decoding, which breaks on some PyAV versions.
    """
    import wave

    import numpy as np
    with wave.open(str(wav), "rb") as w:
        if w.getnchannels() != 1 or w.getsampwidth() != 2:
            raise ValueError("expected 16-bit mono WAV")
        frames = w.readframes(w.getnframes())
    return np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0


def resolve_device(preference: str = "auto") -> tuple[str, str]:
    """Return (device, compute_type)."""
    pref = (preference or "auto").lower()
    if pref in ("auto", "cuda"):
        try:
            import ctranslate2
            if ctranslate2.get_cuda_device_count() > 0:
                return "cuda", "float16"
        except Exception:  # noqa: BLE001 - any import/driver issue means CPU
            pass
        if pref == "cuda":
            pass  # requested but unavailable -> fall through to CPU
    return "cpu", "int8"


def _get_model(name: str, device: str, compute: str):
    key = (name, device)
    if key not in _model_cache:
        from faster_whisper import WhisperModel
        _model_cache.clear()  # keep at most one model in memory
        _model_cache[key] = WhisperModel(name, device=device, compute_type=compute)
    return _model_cache[key]


_cuda_broken = False
CUDA_ERRORS = ("cublas", "cudnn", "cuda", "cudart", "nvrtc")


def _run(wav: Path, model_name: str, device: str, compute: str, language: str | None, duration: float,
         progress_cb: Callable[[float], None] | None) -> dict:
    model = _get_model(model_name, device, compute)
    seg_iter, info = model.transcribe(
        load_wav(wav),
        language=None if not language or language == "auto" else language,
        word_timestamps=True,
        vad_filter=True,
        vad_parameters={"min_silence_duration_ms": 500},
    )
    segments: list[dict] = []
    for seg in seg_iter:
        words = [{"start": round(w.start, 3), "end": round(w.end, 3), "word": w.word} for w in (seg.words or [])]
        segments.append({"start": round(seg.start, 3), "end": round(seg.end, 3), "text": seg.text.strip(), "words": words})
        if progress_cb and duration:
            progress_cb(min(0.99, seg.end / duration))
    return {
        "language": info.language,
        "text": " ".join(s["text"] for s in segments),
        "segments": segments,
        "device": device,
    }


def transcribe(wav: Path, model_name: str, device_pref: str, language: str | None, duration: float,
               progress_cb: Callable[[float], None] | None = None) -> dict:
    """Transcribe with word timestamps. Falls back to CPU if the GPU is detected but its CUDA libraries are missing."""
    global _cuda_broken
    device, compute = ("cpu", "int8") if _cuda_broken else resolve_device(device_pref)
    try:
        return _run(wav, model_name, device, compute, language, duration, progress_cb)
    except RuntimeError as exc:
        if device == "cuda" and any(k in str(exc).lower() for k in CUDA_ERRORS):
            log.warning("CUDA unavailable (%s) - falling back to CPU. See README 'CUDA setup'.", exc)
            _cuda_broken = True
            _model_cache.clear()
            return _run(wav, model_name, "cpu", "int8", language, duration, progress_cb)
        raise
