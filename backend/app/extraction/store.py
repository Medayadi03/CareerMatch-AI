"""Recent analyses kept in process memory so details can be asked for the same document.

Never written to disk; bounded in size and age; the id is random (not the file hash), so
it cannot be guessed from a known document. A restart forgets everything. Used for CVs
and for job offers (one store each).
"""

import secrets
import threading
from collections import OrderedDict
from dataclasses import dataclass
from time import monotonic

from app.documents.layout import LayoutLine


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
        if self._max <= 0:
            return document_id
        with self._lock:
            self._entries[document_id] = StoredAnalysis(value, lines, monotonic())
            while len(self._entries) > self._max:
                self._entries.popitem(last=False)
        return document_id

    def get(self, document_id: str) -> StoredAnalysis[T] | None:
        with self._lock:
            stored = self._entries.get(document_id)
            if stored is not None and monotonic() - stored.created > self._ttl:
                del self._entries[document_id]
                return None
            return stored
