"""Backoff for Neon cold starts. The compute sleeps on the free tier."""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import TypeVar

T = TypeVar("T")


def retry(
    operation: Callable[[], T],
    *,
    attempts: int = 5,
    base_delay: float = 1.0,
    sleeper: Callable[[float], None] = time.sleep,
    on_wait: Callable[[int, float, BaseException], None] | None = None,
    retry_on: tuple[type[BaseException], ...] = (Exception,),
) -> T:
    delay = base_delay
    last: BaseException | None = None
    for attempt in range(1, attempts + 1):
        try:
            return operation()
        except retry_on as exc:
            last = exc
            if attempt == attempts:
                raise
            if on_wait:
                on_wait(attempt, delay, exc)
            sleeper(delay)
            delay *= 2
    assert last is not None
    raise last
