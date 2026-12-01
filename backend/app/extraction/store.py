"""Recent analyses kept in process memory so details can be asked for the same CV.

Never written to disk; bounded in size and age; the id is random (not the file hash), so
it cannot be guessed from a known CV. A restart forgets everything.
"""

import secrets
import threading
from collections import OrderedDict
from dataclasses import dataclass
from time import monotonic

from app.documents.layout import LayoutLine
from app.extraction.models import LlmExtraction


@dataclass(frozen=True)
class StoredAnalysis:
    extraction: LlmExtraction
    lines: dict[str, LayoutLine]
    created: float


class AnalysisStore:
    def __init__(self, max_entries: int, ttl_seconds: float) -> None:
        self._entries: OrderedDict[str, StoredAnalysis] = OrderedDict()
        self._max, self._ttl = max_entries, ttl_seconds
        self._lock = threading.Lock()

    def put(self, extraction: LlmExtraction, lines: dict[str, LayoutLine]) -> str:
        document_id = secrets.token_urlsafe(12)
        if self._max <= 0:
            return document_id
        with self._lock:
            self._entries[document_id] = StoredAnalysis(extraction, lines, monotonic())
            while len(self._entries) > self._max:
                self._entries.popitem(last=False)
        return document_id

    def get(self, document_id: str) -> StoredAnalysis | None:
        with self._lock:
            stored = self._entries.get(document_id)
            if stored is not None and monotonic() - stored.created > self._ttl:
                del self._entries[document_id]
                return None
            return stored
