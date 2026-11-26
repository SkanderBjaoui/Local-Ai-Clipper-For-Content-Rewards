"""Viral score: four LLM sub-scores (0-25 each) -> 0-100, with a heuristic fallback."""
from __future__ import annotations

from pydantic import AliasChoices, BaseModel, Field, field_validator

from app.services import llm

KEYS = ("hook", "curiosity", "emotion", "engagement")


class SubScore(BaseModel):
    score: float = 0
    explanation: str = ""

    @field_validator("score", mode="before")
    @classmethod
    def _clamp(cls, v):
        try:
            return max(0.0, min(25.0, float(v)))
        except (TypeError, ValueError):
            return 0.0


class ScoreResult(BaseModel):
    hook: SubScore
    curiosity: SubScore
    emotion: SubScore
    engagement: SubScore = Field(validation_alias=AliasChoices("engagement", "shareability"))


SYSTEM = (
    "You rate short-form video clips for viral potential. Score each dimension from 0 to 25 and give a one-sentence "
    "explanation. Dimensions: hook (strength of the first 3 seconds), curiosity (open loop / curiosity gap), "
    "emotion (emotional intensity), engagement (shareability and comment-worthiness). "
    'Respond with ONLY JSON: {"hook":{"score":0,"explanation":""},"curiosity":{...},"emotion":{...},"engagement":{...}}.'
)


def combine(res: ScoreResult) -> tuple[int, dict]:
    breakdown = {k: {"score": round(getattr(res, k).score, 1), "explanation": getattr(res, k).explanation} for k in KEYS}
    total = int(round(sum(b["score"] for b in breakdown.values())))
    return max(0, min(100, total)), breakdown


def heuristic(text: str, hook_text: str = "", quality: float = 5.0) -> tuple[int, dict]:
    """Cheap fallback so a clip always gets a score even if the LLM call fails."""
    first = " ".join(text.split()[:12])
    hook = 8 + min(10, 2 * (first.count("?") + first.count("!"))) + (4 if hook_text else 0)
    curiosity = 6 + min(12, 3 * text.count("?"))
    emotion = 6 + min(14, 2 * text.count("!") + 2)
    base = quality / 10 * 25
    engagement = (base + 8) / 2
    raw = {"hook": hook, "curiosity": curiosity, "emotion": emotion, "engagement": engagement}
    breakdown = {k: {"score": round(min(25.0, v), 1), "explanation": "Estimated heuristically (LLM scoring unavailable)."}
                 for k, v in raw.items()}
    return max(0, min(100, int(round(sum(b["score"] for b in breakdown.values()))))), breakdown


def score_clip(model: str, text: str, hook_text: str = "", quality: float = 5.0) -> tuple[int, dict]:
    user = f"Clip transcript:\n\"\"\"\n{text[:3500]}\n\"\"\"\nIntended hook: {hook_text or 'n/a'}\nReturn JSON only."
    try:
        return combine(llm.chat_json(model, SYSTEM, user, ScoreResult, retries=1, timeout=300))
    except llm.LLMError:
        return heuristic(text, hook_text, quality)
