"""Tests for TTL cache and sliding-window rate limiter."""

from __future__ import annotations

import time

from app.services.cache import TTLCache
from app.services.rate_limiter import SlidingWindowRateLimiter


def test_ttl_cache_hits_misses_and_expiration() -> None:
    cache = TTLCache(max_entries=10)
    assert cache.get("k1") is None
    cache.set("k1", {"val": 42}, ttl_seconds=1)
    hit = cache.get("k1")
    assert hit is not None
    assert hit[0] == {"val": 42}

    stats = cache.stats()
    assert stats["hits"] == 1
    assert stats["misses"] == 1
    assert stats["entries"] == 1

    time.sleep(1.05)
    assert cache.get("k1") is None


def test_ttl_cache_eviction_respects_bound() -> None:
    cache = TTLCache(max_entries=10)
    for i in range(15):
        cache.set(f"k{i}", i, ttl_seconds=60)
    assert cache.stats()["entries"] <= 10
    assert cache.stats()["evictions"] >= 5


def test_sliding_window_rate_limiter() -> None:
    limiter = SlidingWindowRateLimiter(max_requests=3, window_seconds=1.0)
    assert limiter.allow("ip1") == (True, 0)
    assert limiter.allow("ip1") == (True, 0)
    assert limiter.allow("ip1") == (True, 0)
    allowed, retry = limiter.allow("ip1")
    assert allowed is False
    assert retry >= 1
    # Separate client key is unaffected
    assert limiter.allow("ip2") == (True, 0)
    time.sleep(1.05)
    assert limiter.allow("ip1") == (True, 0)
