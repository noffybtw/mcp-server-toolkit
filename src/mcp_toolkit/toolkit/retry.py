"""Upstream retry: bounded attempts, full jitter, Retry-After, one deadline, injected clock."""

from __future__ import annotations

import random
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Protocol

import anyio

from .errors import RetryLater


class Clock(Protocol):
    def now(self) -> float: ...

    async def sleep(self, seconds: float) -> None: ...


class SystemClock:
    def now(self) -> float:
        return time.monotonic()

    async def sleep(self, seconds: float) -> None:
        await anyio.sleep(seconds)


@dataclass
class FakeClock:
    """Time moves only when someone sleeps; every wait is recorded."""

    t: float = 0.0
    sleeps: list[float] = field(default_factory=list)

    def now(self) -> float:
        return self.t

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.t += seconds


class Retryable(Exception):
    """Raised by the wrapped call for a failure that may pass on a later attempt."""

    def __init__(self, reason: str, retry_after_s: float | None = None) -> None:
        super().__init__(reason)
        self.reason = reason
        self.retry_after_s = retry_after_s


@dataclass(frozen=True)
class RetryPolicy:
    max_attempts: int = 3
    base_s: float = 0.5
    cap_s: float = 8.0
    deadline_s: float = 20.0
    max_retry_after_s: float = 30.0

    def __post_init__(self) -> None:
        if self.max_attempts < 1:
            raise ValueError("max_attempts must be at least 1")
        if not (0 < self.base_s <= self.cap_s):
            raise ValueError("need 0 < base_s <= cap_s")
        if self.deadline_s <= 0:
            raise ValueError("deadline_s must be positive")

    def backoff(self, retry_number: int, rng: random.Random) -> float:
        """Full jitter: uniform in [0, min(cap, base * 2**n)]."""
        return rng.uniform(0.0, min(self.cap_s, self.base_s * (2**retry_number)))


def parse_retry_after(value: str | None) -> float | None:
    """Seconds from a Retry-After header; anything else (dates included) is ignored."""
    if value is None:
        return None
    try:
        seconds = float(value.strip())
    except ValueError:
        return None
    if seconds != seconds or seconds < 0 or seconds == float("inf"):
        return None
    return seconds


async def call_with_retry[T](
    fn: Callable[[float], Awaitable[T]],
    *,
    policy: RetryPolicy,
    clock: Clock,
    rng: random.Random,
    what: str = "The upstream service",
) -> T:
    """Run `fn(budget_s)`; retry on `Retryable` within the policy; give up with `RetryLater`.

    `budget_s` is the time left until the deadline: `fn` must not take longer (the Todoist client
    cuts its request timeout to it), so the deadline bounds the whole call, waits included.
    """
    deadline = clock.now() + policy.deadline_s
    attempt = 0
    last: Retryable | None = None
    while attempt < policy.max_attempts:
        attempt += 1
        try:
            return await fn(deadline - clock.now())
        except Retryable as exc:
            last = exc
        if attempt >= policy.max_attempts:
            break
        hint = last.retry_after_s
        wait = hint if hint is not None else policy.backoff(attempt - 1, rng)
        if wait > policy.max_retry_after_s or clock.now() + wait >= deadline:
            break
        await clock.sleep(wait)
    assert last is not None
    raise RetryLater(
        f"{what} is not available right now ({last.reason}); gave up after {attempt} "
        "attempt(s). Try the same call again later.",
        retry_after_s=last.retry_after_s,
    )
