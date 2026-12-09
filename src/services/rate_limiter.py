"""Sliding-window per-IP rate limiter (generous 60 req/min/IP default)."""

from __future__ import annotations

from collections import deque
import threading
import time
from typing import Callable

from src.agent.constants import RATE_LIMIT_MAX_REQUESTS, RATE_LIMIT_WINDOW_SECONDS


class RateLimiter:
    """Thread-safe sliding window rate limiter keyed by client IP."""

    def __init__(
        self,
        max_requests: int = RATE_LIMIT_MAX_REQUESTS,
        window_seconds: float = RATE_LIMIT_WINDOW_SECONDS,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self._max_requests = max(1, max_requests)
        self._window = max(1.0, window_seconds)
        self._clock = clock or time.monotonic
        self._buckets: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def allow(self, client_ip: str) -> tuple[bool, int]:
        """Return (allowed, retry_after_seconds) for the given client IP."""
        now = self._clock()
        cutoff = now - self._window
        key = client_ip or "unknown"

        with self._lock:
            bucket = self._buckets.setdefault(key, deque())
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= self._max_requests:
                retry_after = max(1, int(bucket[0] + self._window - now) + 1)
                return False, retry_after
            bucket.append(now)
            return True, 0
