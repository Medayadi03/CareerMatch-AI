"""Recent analyses kept in process memory so details can be asked for the same document.

Bounded in size and age; the id is random (not the file hash), so it cannot be guessed
from a known document. Used for CVs and for job offers (one store each). Offers and
matches stay in memory only. The CV store is a PersistentStore: memory in front of the
local PostgreSQL (app/persistence), so the CV survives expiry and restarts until the
candidate replaces or deletes it.

Every entry belongs to one account (`owner`, docs/AUTH.md): another account asking for the
same id gets nothing, exactly as if the id did not exist (no 403 that would confirm it).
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
LOCAL_OWNER = "local"  # the single candidate when accounts are off (tests only)


@dataclass(frozen=True)
class StoredAnalysis[T]:
    value: T
    lines: dict[str, LayoutLine]
    created: float
    owner: str = LOCAL_OWNER


class AnalysisStore[T]:
    def __init__(self, max_entries: int, ttl_seconds: float) -> None:
        self._entries: OrderedDict[str, StoredAnalysis[T]] = OrderedDict()
        self._max, self._ttl = max_entries, ttl_seconds
        self._lock = threading.Lock()

    def put(self, value: T, lines: dict[str, LayoutLine], owner: str = LOCAL_OWNER) -> str:
        document_id = secrets.token_urlsafe(12)
        self._remember(document_id, value, lines, owner)
        return document_id

    def _remember(
        self, document_id: str, value: T, lines: dict[str, LayoutLine], owner: str
    ) -> None:
        if self._max <= 0:
            return
        with self._lock:
            self._entries[document_id] = StoredAnalysis(value, lines, monotonic(), owner)
            while len(self._entries) > self._max:
                self._entries.popitem(last=False)

    def delete(self, document_id: str, owner: str = LOCAL_OWNER) -> bool:
        with self._lock:
            stored = self._entries.get(document_id)
            if stored is None or stored.owner != owner:
                return False
            del self._entries[document_id]
            return True

    def delete_owner(self, owner: str) -> None:
        with self._lock:
            for document_id in [k for k, v in self._entries.items() if v.owner == owner]:
                del self._entries[document_id]

    def latest(self, owner: str) -> str | None:
        """The owner's most recent analysis still in memory."""
        with self._lock:
            mine = [k for k, v in self._entries.items() if v.owner == owner]
        return next((k for k in reversed(mine) if self.get(k, owner) is not None), None)

    def get(self, document_id: str, owner: str = LOCAL_OWNER) -> StoredAnalysis[T] | None:
        with self._lock:
            stored = self._entries.get(document_id)
            if stored is not None and monotonic() - stored.created > self._ttl:
                del self._entries[document_id]
                return None
            return stored if stored is not None and stored.owner == owner else None


class Repository[T](Protocol):
    def save(
        self, document_id: str, extraction: T, lines: dict[str, LayoutLine], owner: str
    ) -> None: ...

    def load(self, document_id: str, owner: str) -> tuple[T, dict[str, LayoutLine]] | None: ...

    def delete(self, document_id: str, owner: str) -> bool: ...

    def delete_owner(self, owner: str) -> None: ...

    def latest(self, owner: str) -> str | None: ...


class PersistentStore[T](AnalysisStore[T]):
    """Memory first, then the repository. A database error never loses the upload: the
    analysis stays usable in memory and the error is logged (without id or content)."""

    def __init__(self, max_entries: int, ttl_seconds: float, repository: Repository[T]) -> None:
        super().__init__(max_entries, ttl_seconds)
        self.repository = repository
        self.durable = True  # False after a failed write: the page says the CV is not kept

    def put(self, value: T, lines: dict[str, LayoutLine], owner: str = LOCAL_OWNER) -> str:
        """One CV per account: the previous ones are deleted once the new one is saved."""
        AnalysisStore.delete_owner(self, owner)
        document_id = super().put(value, lines, owner)
        try:
            self.repository.save(document_id, value, lines, owner)
            self.durable = True
        except Exception:  # noqa: BLE001 - database down: keep working from memory
            log.warning("cv_store_save_failed")
            self.durable = False
        return document_id

    def get(self, document_id: str, owner: str = LOCAL_OWNER) -> StoredAnalysis[T] | None:
        stored = super().get(document_id, owner)
        if stored is not None:
            return stored
        try:
            found = self.repository.load(document_id, owner)
        except Exception:  # noqa: BLE001
            log.warning("cv_store_load_failed")
            return None
        if found is None:
            return None
        value, lines = found
        self._remember(document_id, value, lines, owner)
        return super().get(document_id, owner)

    def delete(self, document_id: str, owner: str = LOCAL_OWNER) -> bool:
        removed = super().delete(document_id, owner)
        try:
            return self.repository.delete(document_id, owner) or removed
        except Exception:  # noqa: BLE001
            log.warning("cv_store_delete_failed")
            raise

    def delete_owner(self, owner: str) -> None:
        super().delete_owner(owner)
        self.repository.delete_owner(owner)  # an error reaches the caller: nothing half-done

    def latest(self, owner: str) -> str | None:
        try:
            return self.repository.latest(owner) or super().latest(owner)
        except Exception:  # noqa: BLE001
            log.warning("cv_store_latest_failed")
            return super().latest(owner)
