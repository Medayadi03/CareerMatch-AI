"""Shared cache tiers built once from the settings (see tiers.py for the rules)."""

from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

from app.cache.tiers import DiskTier, MemoryTier, RedisTier, TieredCache

if TYPE_CHECKING:
    from app.core.config import Settings


@dataclass
class CacheBackends:
    redis: RedisTier | None = None
    disk: DiskTier | None = None
    ttl_seconds: int = 3600
    caches: dict[str, TieredCache] = field(default_factory=dict)

    def cache(self, namespace: str, memory_entries: int, public_disk: bool = False) -> TieredCache:
        """One cache per namespace. `public_disk` allows L3 for values flagged public."""
        cache = TieredCache(
            namespace,
            MemoryTier(memory_entries),
            self.redis,
            self.disk if public_disk else None,
            self.ttl_seconds,
        )
        self.caches[namespace] = cache
        return cache

    def summary(self) -> dict[str, object]:
        return {
            "tiers": ["memory"]
            + (["redis"] if self.redis else [])
            + (["disk"] if self.disk else []),
            "ttl_seconds": self.ttl_seconds,
            "redis_errors": self.redis.errors if self.redis else None,
            "disk_errors": self.disk.errors if self.disk else None,
            "namespaces": {name: c.stats.summary() for name, c in self.caches.items()},
        }


def backends_from_settings(settings: "Settings") -> CacheBackends:
    redis_tier = None
    if settings.redis_url:
        import redis

        client = redis.Redis.from_url(
            settings.redis_url, socket_timeout=0.25, socket_connect_timeout=0.25
        )
        redis_tier = RedisTier(client)
    disk = DiskTier(Path(settings.cache_disk_dir)) if settings.cache_disk_dir else None
    return CacheBackends(redis_tier, disk, settings.cache_ttl_seconds)
