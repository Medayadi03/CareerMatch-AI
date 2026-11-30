"""Exact-match response cache keyed by everything that can change the output."""

import hashlib
import json
from collections import OrderedDict
from threading import Lock

from app.llm.types import CompletionRequest


def cache_key(request: CompletionRequest, prompt_version: str) -> str:
    material = json.dumps(
        {"v": prompt_version, **request.model_dump()}, sort_keys=True, ensure_ascii=False
    )
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


class ResponseCache:
    """Process-local LRU. Values are validated JSON strings, never raw provider envelopes.

    Deliberately not persisted: CV-derived content must not outlive the process
    until retention/deletion rules exist (see AGENTS.md).
    """

    def __init__(self, max_entries: int = 512) -> None:
        self.max_entries = max_entries
        self._items: OrderedDict[str, str] = OrderedDict()
        self._lock = Lock()

    def get(self, key: str) -> str | None:
        with self._lock:
            value = self._items.get(key)
            if value is not None:
                self._items.move_to_end(key)
            return value

    def put(self, key: str, value: str) -> None:
        if self.max_entries <= 0:
            return
        with self._lock:
            self._items[key] = value
            self._items.move_to_end(key)
            while len(self._items) > self.max_entries:
                self._items.popitem(last=False)

    def __len__(self) -> int:
        return len(self._items)
