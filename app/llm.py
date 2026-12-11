"""The one place that builds the Gemini chat model.

Tests replace `get_chat_model` with a fake, so they never spend free-tier quota.

Model choice (Dec 2026): some Gemini models ignore `temperature` ("fixed sampling"),
and since 2026-12-01 Google serves `gemini-2.5-flash` with one of them. Our rules
require temperature 0 for extraction, so we refuse those models outright.
"""

from typing import Any, Literal

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import BaseMessage
from langchain_google_genai import ChatGoogleGenerativeAI

from app.config import get_settings


class LLMUnavailable(RuntimeError):
    """Gemini cannot be reached or is not configured. Callers send a fixed fallback."""


def _ignores_temperature(model: str) -> bool:
    try:  # private helpers of the pinned langchain-google-genai version
        from langchain_google_genai.chat_models import (
            _serving_model,
            _uses_fixed_sampling_and_disallows_prefill,
        )
    except ImportError:
        return False
    return _uses_fixed_sampling_and_disallows_prefill(_serving_model(model, use_vertexai=False))


def get_chat_model(
    temperature: float = 0.0,
    thinking: Literal["minimal", "low", "medium", "high"] = "low",
    timeout: float = 60,
    model: str | None = None,
) -> BaseChatModel:
    """Gemini chat model. Low thinking keeps short structured tasks fast and
    inside the free-tier budget; default thinking timed out (504) on Kanglish."""
    settings = get_settings()
    key = settings.gemini_api_key
    if key is None or not key.get_secret_value().strip():
        raise LLMUnavailable("GEMINI_API_KEY is not set in .env")
    model = model or settings.gemini_model
    if _ignores_temperature(model):
        raise LLMUnavailable(
            f"{model} ignores temperature; "
            "use gemini-3.1-flash-lite (extraction must run at temperature 0)"
        )
    return ChatGoogleGenerativeAI(
        model=model,
        api_key=key,
        temperature=temperature,
        thinking_config={"thinking_level": thinking.upper()},
        max_retries=3,  # retry with exponential backoff (rate limits, 5xx)
        timeout=timeout,
    )


def message_text(message: BaseMessage | Any) -> str:
    """Plain text of a model reply. Gemini 3 returns a list of content blocks."""
    content = getattr(message, "content", message)
    if isinstance(content, str):
        return content.strip()
    parts = []
    for block in content or []:
        if isinstance(block, str):
            parts.append(block)
        elif isinstance(block, dict) and block.get("type") == "text":
            parts.append(block.get("text", ""))
    return "".join(parts).strip()
