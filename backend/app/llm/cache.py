"""Exact-match response cache keyed by everything that can change the output.

Values are validated JSON strings, never raw provider envelopes. Prompts can hold CV text,
so responses are private: memory (L1) and, when configured, local Redis (L2) with the
1-hour expiry; never disk. Keys are SHA-256 digests (see app/cache/tiers.py).
"""

import hashlib
import json

from app.cache.tiers import MemoryTier, TieredCache
from app.llm.types import CompletionRequest

NAMESPACE = "llm:v1"


def cache_key(request: CompletionRequest, prompt_version: str) -> str:
    material = json.dumps(
        {"v": prompt_version, **request.model_dump()}, sort_keys=True, ensure_ascii=False
    )
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


class ResponseCache:
    def __init__(self, max_entries: int = 512, tiered: TieredCache | None = None) -> None:
        self.max_entries = max_entries
        self.tiered = (
            tiered if tiered is not None else TieredCache(NAMESPACE, MemoryTier(max_entries))
        )

    def get(self, key: str) -> str | None:
        if self.max_entries <= 0:
            return None
        value = self.tiered.get(key)
        return value.decode("utf-8") if value is not None else None

    def put(self, key: str, value: str) -> None:
        if self.max_entries <= 0:
            return
        self.tiered.put(key, value.encode("utf-8"), public=False)

    def __len__(self) -> int:
        return len(self.tiered.memory)
