"""Sliding-window rate limiter for provider throttling and API endpoint protection."""

from __future__ import annotations

import math
import threading
import time
from collections import deque


class SlidingWindowRateLimiter:
    """Thread-safe per-key sliding-window rate limiter."""

    def __init__(self, max_requests: int, window_seconds: float = 60.0) -> None:
        self._max_requests = max(1, max_requests)
        self._window_seconds = max(1.0, window_seconds)
        self._lock = threading.Lock()
        self._buckets: dict[str, deque[float]] = {}

    def allow(self, key: str = "default") -> tuple[bool, int]:
        """Check and record one request for ``key``.

        Returns ``(allowed, retry_after_seconds)``.
        """
        now = time.monotonic()
        cutoff = now - self._window_seconds
        with self._lock:
            bucket = self._buckets.get(key)
            if bucket is None:
                bucket = deque()
                self._buckets[key] = bucket
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= self._max_requests:
                retry_after = max(1, math.ceil(self._window_seconds - (now - bucket[0])))
                return False, retry_after
            bucket.append(now)
            # Opportunistic cleanup when key cardinality grows
            if len(self._buckets) > 2048:
                stale_keys = [
                    k for k, q in self._buckets.items() if not q or q[-1] <= cutoff
                ]
                for k in stale_keys:
                    del self._buckets[k]
            return True, 0

    def remaining(self, key: str = "default") -> int:
        now = time.monotonic()
        cutoff = now - self._window_seconds
        with self._lock:
            bucket = self._buckets.get(key)
            if not bucket:
                return self._max_requests
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            return max(0, self._max_requests - len(bucket))
