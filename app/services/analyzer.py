"""LLM highlight detection: windowed prompts -> validated JSON -> sentence-snapped, de-duplicated clips."""
from __future__ import annotations

import bisect
import math
from typing import Callable, Literal

from pydantic import BaseModel, Field, field_validator

from app.services import llm

CATEGORIES = ("funny", "opinion", "story", "debate", "hook")
SENT_END = (".", "?", "!", "…")
WINDOW_SECONDS = 540   # ~9 min
OVERLAP_SECONDS = 60


class LLMHighlight(BaseModel):
    start: float
    end: float
    title: str = Field(min_length=1, max_length=300)
    category: Literal["funny", "opinion", "story", "debate", "hook"] = "hook"
    reason: str = ""
    hook_text: str = ""
    quality: float = 5.0

    @field_validator("category", mode="before")
    @classmethod
    def _cat(cls, v):
        v = str(v).strip().lower()
        return v if v in CATEGORIES else "hook"

    @field_validator("quality", mode="before")
    @classmethod
    def _q(cls, v):
        try:
            return max(0.0, min(10.0, float(v)))
        except (TypeError, ValueError):
            return 5.0


class LLMHighlightList(BaseModel):
    highlights: list[LLMHighlight]


SYSTEM_PROMPT = (
    "You are an expert short-form video editor. You find the most engaging moments in a podcast/video transcript "
    "that work as standalone 9:16 clips for YouTube Shorts, TikTok and Reels. "
    "Respond with ONLY a JSON object of the form "
    '{"highlights":[{"start":<seconds>,"end":<seconds>,"title":"<catchy title>","category":"funny|opinion|story|debate|hook",'
    '"reason":"<why this works>","hook_text":"<the opening line that grabs attention>","quality":<1-10>}]}. '
    "start/end are absolute seconds taken from the transcript timestamps."
)


def make_windows(segments: list[dict], window: int = WINDOW_SECONDS, overlap: int = OVERLAP_SECONDS) -> list[tuple[float, float, list[dict]]]:
    if not segments:
        return []
    total = segments[-1]["end"]
    windows, start = [], 0.0
    step = window - overlap
    while start < total:
        end = start + window
        segs = [s for s in segments if s["end"] > start and s["start"] < end]
        if segs:
            windows.append((start, end, segs))
        if end >= total:
            break
        start += step
    return windows


def _window_text(segs: list[dict]) -> str:
    return "\n".join(f"[{s['start']:.1f}] {s['text']}" for s in segs)


# ---- boundary snapping ---------------------------------------------------------
def flatten_words(segments: list[dict]) -> list[dict]:
    words: list[dict] = []
    for seg in segments:
        if seg.get("words"):
            words.extend(seg["words"])
        else:  # no word timestamps: spread evenly across the segment
            toks = seg["text"].split()
            if not toks:
                continue
            step = (seg["end"] - seg["start"]) / len(toks)
            words.extend({"start": seg["start"] + i * step, "end": seg["start"] + (i + 1) * step, "word": t}
                         for i, t in enumerate(toks))
    return words


def sentence_boundaries(segments: list[dict]) -> tuple[list[float], list[float]]:
    words = flatten_words(segments)
    starts: list[float] = []
    ends: list[float] = []
    for i, w in enumerate(words):
        prev = words[i - 1] if i else None
        nxt = words[i + 1] if i + 1 < len(words) else None
        if prev is None or prev["word"].strip().endswith(SENT_END) or w["start"] - prev["end"] > 0.8:
            starts.append(w["start"])
        if nxt is None or w["word"].strip().endswith(SENT_END) or nxt["start"] - w["end"] > 0.8:
            ends.append(w["end"])
    return starts, ends


def _nearest(values: list[float], target: float, tol: float) -> float | None:
    if not values:
        return None
    i = bisect.bisect_left(values, target)
    cands = values[max(0, i - 1): i + 1]
    best = min(cands, key=lambda v: abs(v - target))
    return best if abs(best - target) <= tol else None


def snap(start: float, end: float, starts: list[float], ends: list[float], min_len: float, max_len: float,
         duration: float) -> tuple[float, float] | None:
    s = _nearest(starts, start, 10.0)
    s = start if s is None else s
    lo, hi = s + min_len, min(s + max_len, duration)
    i, j = bisect.bisect_left(ends, lo), bisect.bisect_right(ends, hi)
    cands = ends[i:j]
    if cands:
        e = min(cands, key=lambda v: abs(v - end))
    else:
        e = min(max(end, lo), hi)
    if e - s < min_len * 0.8 or e <= s:
        return None
    return round(s, 2), round(e, 2)


def _overlap(a: tuple[float, float], b: tuple[float, float]) -> float:
    inter = max(0.0, min(a[1], b[1]) - max(a[0], b[0]))
    return inter / max(1e-6, min(a[1] - a[0], b[1] - b[0]))


def refine(raw: list[LLMHighlight], segments: list[dict], duration: float, num_clips: int,
           min_len: float, max_len: float) -> list[dict]:
    starts, ends = sentence_boundaries(segments)
    chosen: list[dict] = []
    for h in sorted(raw, key=lambda x: x.quality, reverse=True):
        if h.end <= h.start or h.start < 0 or h.start > duration:
            continue
        snapped = snap(h.start, h.end, starts, ends, min_len, max_len, duration)
        if not snapped:
            continue
        if any(_overlap(snapped, (c["start"], c["end"])) > 0.2 for c in chosen):
            continue
        chosen.append({"start": snapped[0], "end": snapped[1], "title": h.title.strip(), "category": h.category,
                       "reason": h.reason.strip(), "hook_text": h.hook_text.strip(), "quality": h.quality})
        if len(chosen) >= num_clips:
            break
    return chosen  # already sorted by quality


def find_highlights(segments: list[dict], duration: float, num_clips: int, min_len: int, max_len: int, model: str,
                    progress_cb: Callable[[float], None] | None = None) -> list[dict]:
    windows = make_windows(segments)
    per_window = max(3, math.ceil(num_clips * 2 / max(1, len(windows))))
    raw: list[LLMHighlight] = []
    errors: list[str] = []
    for i, (ws, we, segs) in enumerate(windows):
        user = (f"Transcript window ({ws:.0f}s - {we:.0f}s), one line per segment as [start_seconds] text:\n\n"
                f"{_window_text(segs)}\n\n"
                f"Pick up to {per_window} self-contained moments, each between {min_len} and {max_len} seconds long, "
                "that start with a strong hook and end on a complete thought. Return JSON only.")
        try:
            result = llm.chat_json(model, SYSTEM_PROMPT, user, LLMHighlightList)
            raw.extend(result.highlights)
        except llm.LLMUnavailable:
            raise
        except llm.LLMError as exc:
            errors.append(str(exc))
        if progress_cb:
            progress_cb((i + 1) / len(windows))
    picked = refine(raw, segments, duration, num_clips, min_len, max_len)
    if not picked:
        detail = f" ({errors[-1]})" if errors else ""
        raise RuntimeError("No usable highlights were found in this video" + detail)
    return picked
