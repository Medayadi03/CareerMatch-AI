"""Local embeddings through Ollama (/api/embed). The user chose bge-m3 (2026-12-04).

Same safety rules as the chat provider: no proxy, no redirect, bounded response. Vectors
are cached by text through the multi-level cache (app/cache): memory, then local Redis
(1-hour expiry), keyed by SHA-256 digests. Only texts the `public` predicate accepts (names
of the shipped taxonomy) may be written to disk; CV passages never are.
"""

import json
import math
from array import array
from collections.abc import Callable
from typing import Protocol
from urllib.error import URLError
from urllib.request import ProxyHandler, Request, build_opener

from app.cache.tiers import MemoryTier, TieredCache
from app.llm.providers import _NoRedirect


class EmbeddingError(Exception):
    pass


class Embedder(Protocol):
    model: str

    def embed(self, texts: list[str]) -> list[list[float]]: ...


def cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    norms = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))
    return dot / norms if norms else 0.0


class OllamaEmbedder:
    def __init__(
        self,
        base_url: str,
        model: str,
        timeout_seconds: float,
        cache_entries: int = 4096,
        cache: TieredCache | None = None,
        public: Callable[[str], bool] | None = None,
    ) -> None:
        self.base_url = base_url
        self.model = model
        self.timeout_seconds = timeout_seconds
        self.cache = (
            cache
            if cache is not None
            else TieredCache(f"emb:v1:{model}", MemoryTier(cache_entries))
        )
        self.public = public or (lambda _text: False)

    def _request(self, texts: list[str]) -> list[list[float]]:
        payload = {"model": self.model, "input": texts, "keep_alive": "10m", "truncate": True}
        request = Request(
            self.base_url + "/api/embed",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with build_opener(ProxyHandler({}), _NoRedirect()).open(
                request, timeout=self.timeout_seconds
            ) as response:
                raw = response.read(50_000_001)
        except (URLError, OSError):
            raise EmbeddingError("embeddings_unreachable_or_timeout") from None
        if len(raw) > 50_000_000:
            raise EmbeddingError("embeddings_response_too_large")
        try:
            vectors = json.loads(raw)["embeddings"]
        except (ValueError, KeyError, TypeError):
            raise EmbeddingError("embeddings_malformed_response") from None
        if not isinstance(vectors, list) or len(vectors) != len(texts):
            raise EmbeddingError("embeddings_malformed_response")
        return [[float(x) for x in vector] for vector in vectors]

    def embed(self, texts: list[str]) -> list[list[float]]:
        found: dict[str, list[float]] = {}
        for text in dict.fromkeys(texts):
            packed = self.cache.get(text)
            if packed is not None:
                found[text] = unpack(packed)
        missing = [t for t in dict.fromkeys(texts) if t not in found]
        for start in range(0, len(missing), 64):
            batch = missing[start : start + 64]
            for text, vector in zip(batch, self._request(batch), strict=True):
                found[text] = vector
                self.cache.put(text, pack(vector), public=self.public(text))
        return [found[text] for text in texts]


def pack(vector: list[float]) -> bytes:
    """float32, as bge-m3 computes them: 4 KB per 1024-dim vector instead of ~20 KB of JSON."""
    return array("f", vector).tobytes()


def unpack(data: bytes) -> list[float]:
    values = array("f")
    values.frombytes(data)
    return values.tolist()
