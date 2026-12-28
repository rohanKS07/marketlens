"""Thread-safe in-memory TTL cache with freshness tracking and eviction."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Generic, TypeVar

T = TypeVar("T")


@dataclass
class CacheEntry(Generic[T]):
    value: T
    cached_at: datetime
    expires_monotonic: float
    ttl_seconds: int


class TTLCache:
    """Bounded TTL cache that exposes hit/miss stats and cached timestamps."""

    def __init__(self, max_entries: int = 500) -> None:
        self._max_entries = max(10, max_entries)
        self._lock = threading.Lock()
        self._store: dict[str, CacheEntry[object]] = {}
        self._hits = 0
        self._misses = 0
        self._evictions = 0

    def get(self, key: str) -> tuple[object, datetime] | None:
        now_mono = time.monotonic()
        with self._lock:
            entry = self._store.get(key)
            if entry is None:
                self._misses += 1
                return None
            if now_mono >= entry.expires_monotonic:
                del self._store[key]
                self._misses += 1
                return None
            self._hits += 1
            return entry.value, entry.cached_at

    def set(self, key: str, value: object, ttl_seconds: int) -> datetime:
        ttl = max(1, ttl_seconds)
        now_mono = time.monotonic()
        cached_at = datetime.now(timezone.utc)
        with self._lock:
            if len(self._store) >= self._max_entries and key not in self._store:
                self._evict_expired_or_oldest(now_mono)
            self._store[key] = CacheEntry(
                value=value,
                cached_at=cached_at,
                expires_monotonic=now_mono + ttl,
                ttl_seconds=ttl,
            )
        return cached_at

    def _evict_expired_or_oldest(self, now_mono: float) -> None:
        expired = [k for k, v in self._store.items() if now_mono >= v.expires_monotonic]
        for k in expired:
            del self._store[k]
            self._evictions += 1
        if len(self._store) >= self._max_entries:
            oldest_key = min(
                self._store.items(), key=lambda item: item[1].expires_monotonic
            )[0]
            del self._store[oldest_key]
            self._evictions += 1

    def clear(self) -> None:
        with self._lock:
            self._store.clear()

    def stats(self) -> dict[str, int | float]:
        now_mono = time.monotonic()
        with self._lock:
            active_entries = sum(
                1 for v in self._store.values() if now_mono < v.expires_monotonic
            )
            total_requests = self._hits + self._misses
            hit_rate = round((self._hits / total_requests) * 100, 1) if total_requests else 0.0
            return {
                "entries": active_entries,
                "max_entries": self._max_entries,
                "hits": self._hits,
                "misses": self._misses,
                "evictions": self._evictions,
                "hit_rate_percent": hit_rate,
            }
