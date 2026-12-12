"""Multi-level cache: L1 memory (LRU), L2 local Redis (TTL), L3 disk (public data only).

User's choice (2026-12-08): 'Mémoire + Redis, TTL 1 h'.
- Keys are SHA-256 digests of (namespace, key): no raw CV text ever reaches Redis or disk.
- Values are opaque bytes (validated JSON, packed float32 vectors).
- CV-derived values ("private") live in L1 and in Redis for at most `ttl_seconds` (1 h).
  Only values marked "public" by the caller (taxonomy names, lexicon terms) are written to
  disk, where they survive restarts.
- Every tier is optional and best effort: a Redis or disk failure is counted, never raised;
  after a Redis error the tier rests for `cooldown_seconds` instead of slowing each call.
"""

import hashlib
import os
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path
from threading import Lock
from typing import Protocol


class Store(Protocol):
    """A key-value tier. Keys are hex digests; failures return None / do nothing."""

    name: str

    def get(self, key: str) -> bytes | None: ...

    def put(self, key: str, value: bytes, ttl_seconds: int | None) -> None: ...


class MemoryTier:
    """Process-local LRU (lost on restart). TTL is applied at read time."""

    name = "memory"

    def __init__(self, max_entries: int) -> None:
        self.max_entries = max_entries
        self._items: OrderedDict[str, tuple[bytes, float | None]] = OrderedDict()
        self._lock = Lock()

    def get(self, key: str) -> bytes | None:
        with self._lock:
            item = self._items.get(key)
            if item is None:
                return None
            value, expires = item
            if expires is not None and expires < time.monotonic():
                del self._items[key]
                return None
            self._items.move_to_end(key)
            return value

    def put(self, key: str, value: bytes, ttl_seconds: int | None) -> None:
        if self.max_entries <= 0:
            return
        expires = time.monotonic() + ttl_seconds if ttl_seconds else None
        with self._lock:
            self._items[key] = (value, expires)
            self._items.move_to_end(key)
            while len(self._items) > self.max_entries:
                self._items.popitem(last=False)

    def __len__(self) -> int:
        return len(self._items)


class RedisClient(Protocol):
    def get(self, name: str) -> object: ...

    def set(self, name: str, value: bytes, ex: int | None = None) -> object: ...


class RedisTier:
    """Shared local Redis (internal Docker network only). Every key expires."""

    name = "redis"

    def __init__(
        self, client: RedisClient, prefix: str = "cm:", cooldown_seconds: float = 30
    ) -> None:
        self.client = client
        self.prefix = prefix
        self.cooldown_seconds = cooldown_seconds
        self.errors = 0
        self._resting_until = 0.0

    def _available(self) -> bool:
        return time.monotonic() >= self._resting_until

    def _failed(self) -> None:
        self.errors += 1
        self._resting_until = time.monotonic() + self.cooldown_seconds

    def get(self, key: str) -> bytes | None:
        if not self._available():
            return None
        try:
            value = self.client.get(self.prefix + key)
        except Exception:  # noqa: BLE001 - any client/network error: the tier is skipped
            self._failed()
            return None
        return value if isinstance(value, bytes) else None

    def put(self, key: str, value: bytes, ttl_seconds: int | None) -> None:
        if not self._available() or not ttl_seconds:
            return  # nothing is ever written to Redis without an expiry
        try:
            self.client.set(self.prefix + key, value, ex=ttl_seconds)
        except Exception:  # noqa: BLE001
            self._failed()


class DiskTier:
    """Files under `root`, one per key. Public data only (enforced by TieredCache)."""

    name = "disk"

    def __init__(self, root: Path, max_bytes: int = 64 * 1024 * 1024) -> None:
        self.root = root
        self.max_bytes = max_bytes
        self.errors = 0

    def _path(self, key: str) -> Path:
        return self.root / key[:2] / f"{key}.bin"

    def get(self, key: str) -> bytes | None:
        try:
            return self._path(key).read_bytes()
        except FileNotFoundError:
            return None
        except OSError:
            self.errors += 1
            return None

    def put(self, key: str, value: bytes, ttl_seconds: int | None) -> None:
        del ttl_seconds  # public data is versioned by namespace, not by time
        if len(value) > self.max_bytes:
            return
        path = self._path(key)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            temporary = path.with_suffix(f".{os.getpid()}.tmp")
            temporary.write_bytes(value)
            temporary.replace(path)  # atomic: a reader never sees half a file
        except OSError:
            self.errors += 1


@dataclass
class CacheStats:
    hits: dict[str, int] = field(default_factory=dict)
    misses: int = 0
    writes: int = 0

    def hit(self, tier: str) -> None:
        self.hits[tier] = self.hits.get(tier, 0) + 1

    def summary(self) -> dict[str, object]:
        lookups = sum(self.hits.values()) + self.misses
        return {
            "lookups": lookups,
            "hits": dict(self.hits),
            "misses": self.misses,
            "writes": self.writes,
            "hit_rate": round(sum(self.hits.values()) / lookups, 3) if lookups else None,
        }


class TieredCache:
    """Read L1 -> L2 -> L3, promote a hit to the faster tiers; write to the allowed tiers."""

    def __init__(
        self,
        namespace: str,
        memory: MemoryTier,
        redis: Store | None = None,
        disk: Store | None = None,
        ttl_seconds: int = 3600,
    ) -> None:
        self.namespace = namespace
        self.memory = memory
        self.redis = redis
        self.disk = disk
        self.ttl_seconds = ttl_seconds
        self.stats = CacheStats()
        self._lock = Lock()

    def digest(self, key: str) -> str:
        return hashlib.sha256(f"{self.namespace}\0{key}".encode()).hexdigest()

    def get(self, key: str) -> bytes | None:
        digest = self.digest(key)
        value = self.memory.get(digest)
        if value is not None:
            self._count(self.memory.name)
            return value
        for tier in (self.redis, self.disk):
            if tier is None:
                continue
            value = tier.get(digest)
            if value is not None:
                self._count(tier.name)
                self.memory.put(digest, value, self.ttl_seconds if tier is self.redis else None)
                if tier is self.disk and self.redis is not None:
                    self.redis.put(digest, value, self.ttl_seconds)
                return value
        with self._lock:
            self.stats.misses += 1
        return None

    def put(
        self, key: str, value: bytes, public: bool = False, ttl_seconds: int | None = None
    ) -> None:
        """`public=True` only for data that holds nothing from a CV (taxonomy names...).
        `ttl_seconds` overrides the expiry, for values the caller knows hold no CV data
        (offer extraction, 24 h, user's choice 2026-12-12)."""
        digest = self.digest(key)
        ttl = ttl_seconds or self.ttl_seconds
        self.memory.put(digest, value, None if public else ttl)
        if self.redis is not None:
            self.redis.put(digest, value, ttl)
        if public and self.disk is not None:
            self.disk.put(digest, value, None)
        with self._lock:
            self.stats.writes += 1

    def _count(self, tier: str) -> None:
        with self._lock:
            self.stats.hit(tier)
