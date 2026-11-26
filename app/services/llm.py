"""Ollama client with strict-JSON validation and corrective retries."""
from __future__ import annotations

import json
from typing import TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from app.config import get_settings

T = TypeVar("T", bound=BaseModel)


class LLMError(RuntimeError):
    pass


class LLMUnavailable(LLMError):
    """Ollama is not reachable or the model is missing - retrying will not help."""


def _post_chat(model: str, messages: list[dict], timeout: float) -> str:
    url = get_settings().ollama_url.rstrip("/") + "/api/chat"
    payload = {"model": model, "messages": messages, "stream": False, "format": "json",
               "options": {"temperature": 0.3, "num_ctx": 8192}}
    try:
        r = httpx.post(url, json=payload, timeout=timeout)
    except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
        raise LLMUnavailable(f"Ollama is not reachable at {get_settings().ollama_url}. Start Ollama and try again.") from exc
    except httpx.HTTPError as exc:
        raise LLMError(f"Ollama request failed: {exc}") from exc
    if r.status_code == 404:
        raise LLMUnavailable(f"Ollama model '{model}' is not installed. Run: ollama pull {model}")
    if r.status_code >= 400:
        raise LLMError(f"Ollama returned HTTP {r.status_code}: {r.text[:200]}")
    return r.json().get("message", {}).get("content", "")


def chat_json(model: str, system: str, user: str, schema: type[T], retries: int = 2, timeout: float = 900) -> T:
    messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    last = "unknown error"
    for _ in range(retries + 1):
        content = _post_chat(model, messages, timeout)
        try:
            return schema.model_validate(json.loads(content))
        except (ValueError, ValidationError) as exc:
            last = str(exc)[:400]
            messages += [
                {"role": "assistant", "content": content[:4000]},
                {"role": "user", "content": f"That reply was not valid for the required schema ({last}). "
                                            "Reply again with ONLY the corrected JSON object, nothing else."},
            ]
    raise LLMError(f"The model did not return valid JSON after {retries + 1} attempts: {last}")


def list_models() -> list[str]:
    try:
        r = httpx.get(get_settings().ollama_url.rstrip("/") + "/api/tags", timeout=3)
        return [m["name"] for m in r.json().get("models", [])]
    except Exception:  # noqa: BLE001
        return []
