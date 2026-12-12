"""In-memory sliding-window rate limiter (single process, local deployment).

Used against password guessing and account flooding: attempts per client address and
per account. A multi-instance deployment would move these counters to Redis.
"""

import threading
from collections import deque
from time import monotonic


class RateLimiter:
    def __init__(self, limit: int, window_seconds: float, max_keys: int = 10_000) -> None:
        self.limit, self.window, self.max_keys = limit, window_seconds, max_keys
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def allow(self, key: str, now: float | None = None) -> bool:
        """Count one attempt; False when the key already used its quota in the window."""
        moment = monotonic() if now is None else now
        with self._lock:
            hits = self._hits.setdefault(key, deque())
            while hits and moment - hits[0] >= self.window:
                hits.popleft()
            if len(hits) >= self.limit:
                return False
            hits.append(moment)
            if len(self._hits) > self.max_keys:  # bounded memory: forget idle keys
                for idle in [k for k, v in self._hits.items() if not v][: self.max_keys // 10]:
                    del self._hits[idle]
            return True

    def retry_after(self, key: str, now: float | None = None) -> int:
        moment = monotonic() if now is None else now
        with self._lock:
            hits = self._hits.get(key)
            return max(1, int(self.window - (moment - hits[0])) + 1) if hits else 1

    def reset(self, key: str) -> None:
        with self._lock:
            self._hits.pop(key, None)
