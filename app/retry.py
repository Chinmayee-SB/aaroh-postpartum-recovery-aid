"""Retry with exponential backoff for external calls (WhatsApp Graph API).

Gemini calls retry inside the langchain client (`max_retries` in app/llm.py).
"""

import logging
import time
from collections.abc import Callable
from typing import TypeVar

log = logging.getLogger(__name__)

T = TypeVar("T")


class RetryError(RuntimeError):
    """All attempts failed. The message names the operation; the cause is chained."""


def with_retry(
    fn: Callable[[], T],
    *,
    what: str,
    attempts: int = 3,
    base_delay: float = 1.0,
    retry_on: tuple[type[BaseException], ...] = (Exception,),
    sleep: Callable[[float], None] | None = None,
) -> T:
    """Call `fn` up to `attempts` times, waiting 1s, 2s, 4s... between tries."""
    last: BaseException | None = None
    for attempt in range(1, attempts + 1):
        try:
            return fn()
        except retry_on as exc:
            last = exc
            if attempt < attempts:
                delay = base_delay * 2 ** (attempt - 1)
                log.warning(
                    "%s failed (attempt %d/%d, %s); retrying in %.0fs",
                    what, attempt, attempts, type(exc).__name__, delay,
                )
                (sleep or time.sleep)(delay)
    raise RetryError(f"{what} failed after {attempts} attempts: {last}") from last
