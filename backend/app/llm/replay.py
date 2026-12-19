"""Recorded model answers ("cassettes") so the evaluation runs without a model server.

`record`: every request goes to the real provider (local Ollama) and its answer is stored.
`replay`: answers come from the store only; a request never seen raises `replay_miss`
(the prompt, the input or the model changed: record again, locally). The key is the whole
request (model, messages, JSON schema, budgets), so a replayed answer is exactly the one
the model gave to that exact question. Only synthetic evaluation texts are recorded.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from threading import Lock
from typing import Literal

from app.llm.providers import LlmProvider, ProviderError
from app.llm.types import Completion, CompletionRequest

ReplayMode = Literal["record", "replay"]


def request_key(request: CompletionRequest) -> str:
    material = json.dumps(request.model_dump(mode="json"), sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


class ReplayProvider:
    name = "replay"

    def __init__(self, store: Path, mode: ReplayMode, inner: LlmProvider | None = None) -> None:
        if mode == "record" and inner is None:
            raise ValueError("record mode needs the real provider")
        self.store, self.mode, self.inner = store, mode, inner
        self._answers: dict[str, dict[str, object]] = (
            json.loads(store.read_text(encoding="utf-8")) if store.exists() else {}
        )
        self._used: set[str] = set()
        self._lock = Lock()
        self.misses = 0

    def complete(self, request: CompletionRequest) -> Completion:
        key = request_key(request)
        with self._lock:
            known = self._answers.get(key)
            if known is not None:
                self._used.add(key)
        if known is not None:
            return Completion.model_validate(known)
        if self.mode == "replay" or self.inner is None:
            with self._lock:
                self.misses += 1
            raise ProviderError("replay_miss")
        completion = self.inner.complete(request)  # errors are not recorded
        with self._lock:
            self._answers[key] = completion.model_dump(mode="json")
            self._used.add(key)
        return completion

    def save(self) -> int:
        """Write the answers used by this run (stale ones are dropped); returns their count."""
        with self._lock:
            kept = {key: self._answers[key] for key in sorted(self._used)}
        self.store.parent.mkdir(parents=True, exist_ok=True)
        self.store.write_text(
            json.dumps(kept, ensure_ascii=False, indent=0, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        return len(kept)
