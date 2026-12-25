"""Retry a call with exponential backoff.

Generic on purpose: it knows nothing about edge-tts or logging. The caller says which errors are worth
retrying and passes the clock (`sleep`) in, so tests can drive it without waiting.
"""
from typing import Callable, Iterator, Optional, TypeVar

T = TypeVar("T")


def backoff_delays(attempts: int, base_delay: float, max_delay: float = 10.0) -> Iterator[float]:
    """Waits between attempts: attempts-1 values, base_delay * 2**i, each capped at max(max_delay, base_delay)."""
    cap = max(max_delay, base_delay)
    delay = base_delay
    for _ in range(attempts - 1):
        yield delay
        delay = min(delay * 2, cap)  # capped at every step, so no number of attempts can overflow


def call_with_retry(fn: Callable[[], T], *, attempts: int, base_delay: float,
                    is_transient: Callable[[Exception], bool], sleep: Callable[[float], None],
                    on_retry: Optional[Callable[[int, Exception, float], None]] = None,
                    max_delay: float = 10.0) -> T:
    """Call `fn` until it succeeds, retrying transient errors up to `attempts` tries in total.

    A permanent error, or the last attempt's error, is re-raised unchanged. Only `Exception` is caught,
    so KeyboardInterrupt and asyncio.CancelledError always propagate at once.
    """
    if attempts < 1:
        raise ValueError(f"attempts must be >= 1, got {attempts}")
    if base_delay < 0:
        raise ValueError(f"base_delay must be >= 0, got {base_delay}")
    delays = backoff_delays(attempts, base_delay, max_delay)
    for attempt in range(1, attempts + 1):
        try:
            return fn()
        except Exception as e:
            if attempt == attempts or not is_transient(e):
                raise
            delay = next(delays)
            if on_retry:
                on_retry(attempt, e, delay)
            sleep(delay)
    raise AssertionError("unreachable: the loop returns or raises")
