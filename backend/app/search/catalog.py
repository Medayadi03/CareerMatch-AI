"""Local catalogue of public offers, extracted ahead of the searches (user's choice 2026-12-12).

The LLM extraction of an offer is the slow step (about 25 s) and does not depend on any CV:
an offer read once is kept here with its verified extraction (after the skill judge), so a
search only runs the deterministic matching against the CV (milliseconds) for every offer
already catalogued, and the LLM only for the new ones.
- Public data only: the offer as published (title, company, text, link, logo) and what was
  extracted from it. Nothing from a CV, no account, no score.
- An entry is reused only for the same text (SHA-256) and the same extraction version
  (method, prompt, schema, model); otherwise it is extracted again.
- Retention: an offer not seen in a source for `retention_days` is deleted; the source page
  stays the reference (the link is always shown, the offer is never republished).
- PostgreSQL (internal Docker network) when configured, memory otherwise.
"""

import hashlib
import json
import logging
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from threading import Lock
from typing import Protocol

import psycopg

from app.offers.models import OfferExtraction, OfferProfile
from app.search.models import SourceOffer

log = logging.getLogger("careermatch.catalog")

MAX_ATTEMPTS = 3  # an offer that fails this often is left aside until its text changes

SCHEMA = """
CREATE TABLE IF NOT EXISTS offer_catalog (
    url TEXT PRIMARY KEY,
    source TEXT NOT NULL,
    text_hash TEXT NOT NULL,
    offer JSONB NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    version TEXT NOT NULL DEFAULT '',
    extraction JSONB,
    priority REAL NOT NULL DEFAULT 0,
    attempts INTEGER NOT NULL DEFAULT 0,
    seen_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    extracted_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS offer_catalog_queue
    ON offer_catalog (status, priority DESC, seen_at DESC);
"""


def text_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Catalogued:
    extraction: OfferExtraction
    logo: str | None


class Catalog(Protocol):
    def ready(self, offers: Sequence[SourceOffer]) -> dict[str, Catalogued]:
        """Offers already extracted (same text, same version), by URL."""
        ...

    def save(self, offer: SourceOffer, extraction: OfferExtraction) -> None: ...

    def enqueue(self, offers: Sequence[tuple[SourceOffer, float]]) -> None:
        """Offers to extract in the background, with a priority (higher first)."""
        ...

    def next_pending(self) -> SourceOffer | None: ...

    def fail(self, offer: SourceOffer) -> None: ...

    def counts(self) -> dict[str, int]: ...

    def purge(self) -> int: ...


@dataclass
class _Entry:
    offer: SourceOffer
    text_hash: str
    status: str = "pending"
    version: str = ""
    extraction: OfferExtraction | None = None
    priority: float = 0.0
    attempts: int = 0
    seen_at: datetime = datetime.min.replace(tzinfo=UTC)


class MemoryCatalog:
    """Same contract as PostgresCatalog, kept in the process (tests, no database)."""

    def __init__(self, version: str, retention_days: int = 21) -> None:
        self.version = version
        self.retention = timedelta(days=retention_days)
        self._entries: dict[str, _Entry] = {}
        self._lock = Lock()

    def _current(self, entry: _Entry) -> bool:
        return entry.status == "ready" and entry.version == self.version

    def ready(self, offers: Sequence[SourceOffer]) -> dict[str, Catalogued]:
        found: dict[str, Catalogued] = {}
        with self._lock:
            for offer in offers:
                entry = self._entries.get(offer.url)
                if entry and entry.extraction and self._current(entry):
                    if entry.text_hash == text_hash(offer.text):
                        found[offer.url] = Catalogued(entry.extraction, entry.offer.logo)
        return found

    def save(self, offer: SourceOffer, extraction: OfferExtraction) -> None:
        with self._lock:
            entry = self._entries.get(offer.url) or _Entry(offer, text_hash(offer.text))
            entry.offer, entry.text_hash = offer, text_hash(offer.text)
            entry.status, entry.version, entry.extraction = "ready", self.version, extraction
            entry.seen_at = datetime.now(UTC)
            self._entries[offer.url] = entry

    def enqueue(self, offers: Sequence[tuple[SourceOffer, float]]) -> None:
        now = datetime.now(UTC)
        with self._lock:
            for offer, priority in offers:
                digest = text_hash(offer.text)
                entry = self._entries.get(offer.url)
                if entry is None or entry.text_hash != digest:
                    self._entries[offer.url] = _Entry(offer, digest, priority=priority, seen_at=now)
                    continue
                entry.priority, entry.seen_at = max(entry.priority, priority), now

    def next_pending(self) -> SourceOffer | None:
        with self._lock:
            waiting = [
                e
                for e in self._entries.values()
                if not self._current(e) and e.attempts < MAX_ATTEMPTS
            ]
            if not waiting:
                return None
            return max(waiting, key=lambda e: (e.priority, e.seen_at)).offer

    def fail(self, offer: SourceOffer) -> None:
        with self._lock:
            entry = self._entries.get(offer.url)
            if entry:
                entry.attempts += 1
                entry.status = "failed"

    def counts(self) -> dict[str, int]:
        with self._lock:
            ready = sum(1 for e in self._entries.values() if self._current(e))
            failed = sum(1 for e in self._entries.values() if e.attempts >= MAX_ATTEMPTS)
            return {
                "ready": ready,
                "pending": len(self._entries) - ready - failed,
                "failed": failed,
            }

    def purge(self) -> int:
        limit = datetime.now(UTC) - self.retention
        with self._lock:
            old = [url for url, e in self._entries.items() if e.seen_at < limit]
            for url in old:
                del self._entries[url]
        return len(old)


class PostgresCatalog:
    """One short connection per call, like the CV repository (a few calls per search)."""

    def __init__(self, url: str, version: str, retention_days: int = 21) -> None:
        self.url = url
        self.version = version
        self.retention_days = retention_days
        self._schema_ready = False

    def _connect(self) -> psycopg.Connection[tuple[object, ...]]:
        connection = psycopg.connect(self.url, connect_timeout=5, autocommit=True)
        if not self._schema_ready:
            connection.execute(SCHEMA)
            self._schema_ready = True
        return connection

    def ready(self, offers: Sequence[SourceOffer]) -> dict[str, Catalogued]:
        if not offers:
            return {}
        wanted = {offer.url: text_hash(offer.text) for offer in offers}
        with self._connect() as connection:
            rows = connection.execute(
                "SELECT url, text_hash, extraction, offer->>'logo' FROM offer_catalog "
                "WHERE url = ANY(%s) AND status = 'ready' AND version = %s",
                (list(wanted), self.version),
            ).fetchall()
        found: dict[str, Catalogued] = {}
        for url, digest, extraction, logo in rows:
            if wanted.get(str(url)) != digest:
                continue  # the source changed the text: extracted again
            try:
                parsed = OfferExtraction.model_validate(extraction)
            except ValueError:
                continue
            found[str(url)] = Catalogued(parsed, str(logo) if logo else None)
        return found

    def save(self, offer: SourceOffer, extraction: OfferExtraction) -> None:
        with self._connect() as connection:
            connection.execute(
                "INSERT INTO offer_catalog (url, source, text_hash, offer, status, version, "
                "extraction, extracted_at) VALUES (%s, %s, %s, %s, 'ready', %s, %s, now()) "
                "ON CONFLICT (url) DO UPDATE SET source = EXCLUDED.source, "
                "text_hash = EXCLUDED.text_hash, offer = EXCLUDED.offer, status = 'ready', "
                "version = EXCLUDED.version, extraction = EXCLUDED.extraction, attempts = 0, "
                "seen_at = now(), extracted_at = now()",
                (
                    offer.url,
                    offer.source,
                    text_hash(offer.text),
                    offer.model_dump_json(),
                    self.version,
                    extraction.model_dump_json(),
                ),
            )

    def enqueue(self, offers: Sequence[tuple[SourceOffer, float]]) -> None:
        if not offers:
            return
        rows = [
            (o.url, o.source, text_hash(o.text), o.model_dump_json(), float(p)) for o, p in offers
        ]
        with self._connect() as connection, connection.cursor() as cursor:
            cursor.executemany(
                "INSERT INTO offer_catalog (url, source, text_hash, offer, priority) "
                "VALUES (%s, %s, %s, %s, %s) ON CONFLICT (url) DO UPDATE SET seen_at = now(), "
                "priority = GREATEST(offer_catalog.priority, EXCLUDED.priority), "
                "offer = CASE WHEN offer_catalog.text_hash = EXCLUDED.text_hash "
                "THEN offer_catalog.offer ELSE EXCLUDED.offer END, "
                "status = CASE WHEN offer_catalog.text_hash = EXCLUDED.text_hash "
                "THEN offer_catalog.status ELSE 'pending' END, "
                "attempts = CASE WHEN offer_catalog.text_hash = EXCLUDED.text_hash "
                "THEN offer_catalog.attempts ELSE 0 END, "
                "text_hash = EXCLUDED.text_hash",
                rows,
            )

    def next_pending(self) -> SourceOffer | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT offer FROM offer_catalog WHERE attempts < %s "
                "AND NOT (status = 'ready' AND version = %s) "
                "ORDER BY priority DESC, seen_at DESC LIMIT 1",
                (MAX_ATTEMPTS, self.version),
            ).fetchone()
        if row is None:
            return None
        try:
            return SourceOffer.model_validate(row[0])
        except ValueError:
            return None

    def fail(self, offer: SourceOffer) -> None:
        with self._connect() as connection:
            connection.execute(
                "UPDATE offer_catalog SET attempts = attempts + 1, status = 'failed' "
                "WHERE url = %s",
                (offer.url,),
            )

    def counts(self) -> dict[str, int]:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT count(*) FILTER (WHERE status = 'ready' AND version = %s), "
                "count(*) FILTER (WHERE attempts >= %s), count(*) FROM offer_catalog",
                (self.version, MAX_ATTEMPTS),
            ).fetchone()
        ready, failed, total = (int(v) for v in row) if row else (0, 0, 0)  # type: ignore[call-overload]
        return {"ready": ready, "pending": total - ready - failed, "failed": failed}

    def purge(self) -> int:
        with self._connect() as connection:
            cursor = connection.execute(
                "DELETE FROM offer_catalog WHERE seen_at < now() - make_interval(days => %s)",
                (self.retention_days,),
            )
            return cursor.rowcount


def catalog_version(model: str) -> str:
    """Extraction method, prompt, offer schema and model: any change re-extracts."""
    from app.offers.prompts import PROMPT_VERSION

    method = OfferExtraction.model_fields["method"].default
    profile = OfferProfile.model_fields["schema_version"].default
    schema = json.dumps(
        {"m": method, "p": PROMPT_VERSION, "model": model, "s": profile}, sort_keys=True
    )
    return hashlib.sha256(schema.encode()).hexdigest()[:16]
