"""Thread-safe in-memory per-process sliding-window rate limiter.

Deployment note:
    Protects single-worker local/competition deployments. Multi-worker or
    distributed production deployments should enforce shared rate limits in an
    external store (e.g., Redis) or at the reverse-proxy / API gateway layer.
"""

from __future__ import annotations

import threading
import time
from collections import deque


class PerProcessSlidingWindowLimiter:
    """Thread-safe per-process sliding-window rate limiter with stale-bucket cleanup."""

    def __init__(self, window_seconds: float = 60.0) -> None:
        self._window_seconds = window_seconds
        self._lock = threading.Lock()
        self._hits: dict[str, deque[float]] = {}

    def allow(self, key: str, *, limit: int, now: float | None = None) -> bool:
        """Return True if key is within limit for the current sliding window, else False."""
        current = now if now is not None else time.monotonic()
        cutoff = current - self._window_seconds
        with self._lock:
            stale_keys = [
                bucket_key
                for bucket_key, timestamps in self._hits.items()
                if not timestamps or timestamps[-1] <= cutoff
            ]
            for stale_key in stale_keys:
                del self._hits[stale_key]

            bucket = self._hits.get(key)
            if bucket is None:
                bucket = deque()
                self._hits[key] = bucket
            else:
                while bucket and bucket[0] <= cutoff:
                    bucket.popleft()

            if len(bucket) >= limit:
                if not bucket:
                    self._hits.pop(key, None)
                return False
            bucket.append(current)
            return True

    def reset(self) -> None:
        """Clear all recorded rate-limit buckets (for isolated tests)."""
        with self._lock:
            self._hits.clear()
