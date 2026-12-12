"""Multi-level cache: hashed keys, tier order, promotion, TTL, privacy and failures."""

import time
from pathlib import Path

import pytest

from app.cache import CacheBackends
from app.cache.tiers import DiskTier, MemoryTier, RedisTier, TieredCache
from app.llm.cache import ResponseCache
from app.semantic.embeddings import OllamaEmbedder, pack, unpack

SECRET = "Jean Dupont, 12 rue des Lilas"  # synthetic: stands for raw CV text


class FakeRedis:
    def __init__(self, broken: bool = False) -> None:
        self.data: dict[str, tuple[bytes, int | None]] = {}
        self.broken = broken
        self.calls = 0

    def get(self, name: str) -> object:
        self.calls += 1
        if self.broken:
            raise ConnectionError("down")
        item = self.data.get(name)
        return item[0] if item else None

    def set(self, name: str, value: bytes, ex: int | None = None) -> object:
        self.calls += 1
        if self.broken:
            raise ConnectionError("down")
        self.data[name] = (value, ex)
        return True


def tiered(tmp_path: Path, redis: FakeRedis | None = None) -> TieredCache:
    return TieredCache(
        "test:v1",
        MemoryTier(8),
        RedisTier(redis) if redis is not None else None,
        DiskTier(tmp_path),
        ttl_seconds=3600,
    )


def test_private_values_never_reach_disk_and_keys_are_hashed(tmp_path: Path) -> None:
    redis = FakeRedis()
    cache = tiered(tmp_path, redis)
    cache.put(SECRET, b"value")
    assert not any(tmp_path.rglob("*.bin"))
    ((key, (value, ttl)),) = redis.data.items()
    assert SECRET not in key and "Dupont" not in key and len(key) == len("cm:") + 64
    assert value == b"value" and ttl == 3600  # every Redis key expires (user's choice: 1 h)


def test_public_values_survive_a_restart_on_disk(tmp_path: Path) -> None:
    tiered(tmp_path).put("Python", b"vector", public=True)
    restarted = tiered(tmp_path)  # new process: empty memory
    assert restarted.get("Python") == b"vector"
    assert restarted.stats.hits == {"disk": 1}
    assert restarted.get("Python") == b"vector"  # promoted to memory
    assert restarted.stats.hits == {"disk": 1, "memory": 1}


def test_redis_hit_is_promoted_to_memory(tmp_path: Path) -> None:
    redis = FakeRedis()
    tiered(tmp_path, redis).put("passage", b"v")
    other_worker = tiered(tmp_path, redis)
    assert other_worker.get("passage") == b"v"
    assert other_worker.get("passage") == b"v"
    assert other_worker.stats.hits == {"redis": 1, "memory": 1}
    assert other_worker.get("absent") is None and other_worker.stats.misses == 1


def test_broken_redis_is_skipped_then_rested(tmp_path: Path) -> None:
    redis = FakeRedis(broken=True)
    cache = tiered(tmp_path, redis)
    cache.put("a", b"1")  # no exception
    assert cache.get("a") == b"1"  # memory still serves
    assert cache.get("b") is None
    assert redis.calls == 1  # after the first failure the tier rests (cooldown)
    assert cache.redis is not None and cache.redis.errors == 1  # type: ignore[attr-defined]


def test_memory_tier_lru_and_ttl() -> None:
    memory = MemoryTier(2)
    memory.put("a", b"1", None)
    memory.put("b", b"2", None)
    memory.get("a")
    memory.put("c", b"3", None)
    assert memory.get("b") is None and memory.get("a") == b"1"
    memory.put("d", b"4", 1)
    memory._items["d"] = (b"4", time.monotonic() - 1)  # force expiry
    assert memory.get("d") is None


def test_response_cache_round_trip_and_disabled() -> None:
    cache = ResponseCache(4)
    cache.put("k", '{"a": 1}')
    assert cache.get("k") == '{"a": 1}'
    off = ResponseCache(0)
    off.put("k", "v")
    assert off.get("k") is None


def test_vectors_are_packed_as_float32() -> None:
    vector = [0.5, -0.25, 0.125]
    assert unpack(pack(vector)) == vector
    assert len(pack([0.1] * 1024)) == 4096


class CountingEmbedder(OllamaEmbedder):
    def __init__(self, cache: TieredCache) -> None:
        super().__init__(
            "http://127.0.0.1:11434", "bge-m3", 5, cache=cache, public=lambda t: t == "Python"
        )
        self.requested: list[str] = []

    def _request(self, texts: list[str]) -> list[list[float]]:
        self.requested += texts
        return [[float(len(t)), 1.0] for t in texts]


def test_embedder_uses_the_cache_and_only_public_terms_go_to_disk(tmp_path: Path) -> None:
    redis = FakeRedis()
    first = CountingEmbedder(tiered(tmp_path, redis))
    assert first.embed(["Python", SECRET, "Python"]) == [[6.0, 1.0], [29.0, 1.0], [6.0, 1.0]]
    assert first.requested == ["Python", SECRET]
    assert len(list(tmp_path.rglob("*.bin"))) == 1  # 'Python' only
    second = CountingEmbedder(tiered(tmp_path, redis))  # restart, Redis still up
    second.embed(["Python", SECRET])
    assert second.requested == []
    third = CountingEmbedder(tiered(tmp_path))  # restart without Redis
    third.embed(["Python", SECRET])
    assert third.requested == [SECRET]


def test_backends_summary_reports_counters_only(tmp_path: Path) -> None:
    backends = CacheBackends(None, DiskTier(tmp_path), 3600)
    cache = backends.cache("emb", 4, public_disk=True)
    cache.put(SECRET, b"x")
    cache.get(SECRET)
    summary = backends.summary()
    assert summary["tiers"] == ["memory", "disk"]
    assert SECRET not in str(summary)


@pytest.mark.parametrize("url", ["redis://redis:6379/0", None])
def test_settings_accept_internal_redis_url(url: str | None) -> None:
    from app.core.config import Settings

    assert Settings(redis_url=url).redis_url == url
    with pytest.raises(ValueError):
        Settings(redis_url="redis://user:secret@redis:6379/0")


def test_offer_extraction_lives_24_h_and_cv_answers_keep_1_h(tmp_path: Path) -> None:
    from pydantic import BaseModel

    from app.llm.gateway import LlmGateway
    from app.llm.types import ChatMessage, Completion, CompletionRequest

    class Out(BaseModel):
        value: str

    class Provider:
        name = "scripted"

        def complete(self, request: CompletionRequest) -> Completion:
            return Completion(content='{"value": "ok"}')

    redis = FakeRedis()
    gateway = LlmGateway(Provider(), "m", ResponseCache(8, tiered(tmp_path, redis), 86_400))
    offer = [ChatMessage(role="user", content="- Python\n- Docker")]  # an offer's text only
    cv = [ChatMessage(role="user", content=SECRET)]
    gateway.structured(task="offer", prompt_version="v", messages=offer, output=Out, cv_free=True)
    gateway.structured(task="judge", prompt_version="v", messages=cv, output=Out)
    assert sorted(ttl or 0 for _, ttl in redis.data.values()) == [3600, 86_400]
    assert not any(tmp_path.rglob("*.bin"))  # third-party text and CV: never on disk
