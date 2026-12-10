"""Recent analyses kept in process memory so details can be asked for the same document.

Bounded in size and age; the id is random (not the file hash), so it cannot be guessed
from a known document. Used for CVs and for job offers (one store each). Offers and
matches stay in memory only. The CV store is a PersistentStore: memory in front of the
local PostgreSQL (app/persistence), so the CV survives expiry and restarts until the
candidate replaces or deletes it.
"""

import logging
import secrets
import threading
from collections import OrderedDict
from dataclasses import dataclass
from time import monotonic
from typing import Protocol

from app.documents.layout import LayoutLine

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class StoredAnalysis[T]:
    value: T
    lines: dict[str, LayoutLine]
    created: float


class AnalysisStore[T]:
    def __init__(self, max_entries: int, ttl_seconds: float) -> None:
        self._entries: OrderedDict[str, StoredAnalysis[T]] = OrderedDict()
        self._max, self._ttl = max_entries, ttl_seconds
        self._lock = threading.Lock()

    def put(self, value: T, lines: dict[str, LayoutLine]) -> str:
        document_id = secrets.token_urlsafe(12)
        self._remember(document_id, value, lines)
        return document_id

    def _remember(self, document_id: str, value: T, lines: dict[str, LayoutLine]) -> None:
        if self._max <= 0:
            return
        with self._lock:
            self._entries[document_id] = StoredAnalysis(value, lines, monotonic())
            while len(self._entries) > self._max:
                self._entries.popitem(last=False)

    def delete(self, document_id: str) -> bool:
        with self._lock:
            return self._entries.pop(document_id, None) is not None

    def get(self, document_id: str) -> StoredAnalysis[T] | None:
        with self._lock:
            stored = self._entries.get(document_id)
            if stored is not None and monotonic() - stored.created > self._ttl:
                del self._entries[document_id]
                return None
            return stored


class Repository[T](Protocol):
    def save(self, document_id: str, extraction: T, lines: dict[str, LayoutLine]) -> None: ...

    def load(self, document_id: str) -> tuple[T, dict[str, LayoutLine]] | None: ...

    def delete(self, document_id: str) -> bool: ...


class PersistentStore[T](AnalysisStore[T]):
    """Memory first, then the repository. A database error never loses the upload: the
    analysis stays usable in memory and the error is logged (without id or content)."""

    def __init__(self, max_entries: int, ttl_seconds: float, repository: Repository[T]) -> None:
        super().__init__(max_entries, ttl_seconds)
        self.repository = repository
        self.durable = True  # False after a failed write: the page says the CV is not kept

    def put(self, value: T, lines: dict[str, LayoutLine]) -> str:
        document_id = super().put(value, lines)
        try:
            self.repository.save(document_id, value, lines)
            self.durable = True
        except Exception:  # noqa: BLE001 - database down: keep working from memory
            log.warning("cv_store_save_failed")
            self.durable = False
        return document_id

    def get(self, document_id: str) -> StoredAnalysis[T] | None:
        stored = super().get(document_id)
        if stored is not None:
            return stored
        try:
            found = self.repository.load(document_id)
        except Exception:  # noqa: BLE001
            log.warning("cv_store_load_failed")
            return None
        if found is None:
            return None
        value, lines = found
        self._remember(document_id, value, lines)
        return super().get(document_id)

    def delete(self, document_id: str) -> bool:
        removed = super().delete(document_id)
        try:
            return self.repository.delete(document_id) or removed
        except Exception:  # noqa: BLE001
            log.warning("cv_store_delete_failed")
            raise
