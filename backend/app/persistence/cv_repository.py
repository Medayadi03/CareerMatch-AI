"""Analysed CVs kept in the local PostgreSQL until the candidate replaces or deletes them.

User's choice (2026-12-09): the CV must not expire after 30 minutes. What is stored: the
verified extraction (profile, traces) and the PDF's text lines used as evidence, under a
random id, under the candidate's account (`user_id`, docs/AUTH.md): one CV per account,
the previous one is deleted when a new one is saved. Never the PDF file itself. The
database runs in Docker on the internal network only (no published port, ADR-004).

Retention: until the candidate uploads another CV (the site deletes the previous one) or
clicks « Supprimer mon CV ». A stored analysis from an older schema version is ignored
(the candidate is asked to upload again) instead of being read with the wrong contract.
"""

import json
import logging

import psycopg

from app.documents.layout import LayoutLine
from app.extraction.models import CandidateProfile, LlmExtraction

log = logging.getLogger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS cv_analyses (
    id TEXT PRIMARY KEY,
    schema_version TEXT NOT NULL,
    extraction JSONB NOT NULL,
    lines JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
ALTER TABLE cv_analyses ADD COLUMN IF NOT EXISTS user_id TEXT NOT NULL DEFAULT 'local';
CREATE INDEX IF NOT EXISTS cv_analyses_user ON cv_analyses (user_id, created_at DESC);
"""

Stored = tuple[LlmExtraction, dict[str, LayoutLine]]


def current_version() -> str:
    """Extraction method + profile schema: a change in either makes old rows unreadable."""
    method = LlmExtraction.model_fields["method"].default
    schema = CandidateProfile.model_fields["schema_version"].default
    return f"{method}/{schema}"


class PostgresCvRepository:
    """One short connection per call: a handful of requests per candidate, no pool needed."""

    def __init__(self, url: str, timeout_seconds: float = 5) -> None:
        self.url = url
        self.timeout = int(max(1, timeout_seconds))
        self._schema_ready = False  # created on first use: the API starts even if the DB is late

    def _connect(self) -> psycopg.Connection[tuple[object, ...]]:
        connection = psycopg.connect(self.url, connect_timeout=self.timeout, autocommit=True)
        if not self._schema_ready:
            connection.execute(SCHEMA)
            self._schema_ready = True
        return connection

    def save(
        self,
        document_id: str,
        extraction: LlmExtraction,
        lines: dict[str, LayoutLine],
        owner: str,
    ) -> None:
        with self._connect() as connection, connection.transaction():
            connection.execute(
                "INSERT INTO cv_analyses (id, schema_version, extraction, lines, user_id) "
                "VALUES (%s, %s, %s, %s, %s)",
                (
                    document_id,
                    current_version(),
                    extraction.model_dump_json(),
                    json.dumps([line.model_dump(mode="json") for line in lines.values()]),
                    owner,
                ),
            )
            connection.execute(
                "DELETE FROM cv_analyses WHERE user_id = %s AND id <> %s", (owner, document_id)
            )

    def load(self, document_id: str, owner: str) -> Stored | None:
        with self._connect() as connection:
            row = connection.execute(
                "SELECT schema_version, extraction, lines FROM cv_analyses "
                "WHERE id = %s AND user_id = %s",
                (document_id, owner),
            ).fetchone()
        if row is None:
            return None
        version, extraction, lines = row
        if version != current_version() or not isinstance(lines, list):
            log.info("cv_analysis_outdated_schema")  # never the id or the content
            return None
        parsed = [LayoutLine.model_validate(item) for item in lines]
        return LlmExtraction.model_validate(extraction), {line.id: line for line in parsed}

    def delete(self, document_id: str, owner: str) -> bool:
        with self._connect() as connection:
            cursor = connection.execute(
                "DELETE FROM cv_analyses WHERE id = %s AND user_id = %s", (document_id, owner)
            )
            return cursor.rowcount > 0

    def delete_owner(self, owner: str) -> None:
        with self._connect() as connection:
            connection.execute("DELETE FROM cv_analyses WHERE user_id = %s", (owner,))

    def latest(self, owner: str) -> str | None:
        """The account's CV, if readable with the current schema."""
        with self._connect() as connection:
            row = connection.execute(
                "SELECT id FROM cv_analyses WHERE user_id = %s AND schema_version = %s "
                "ORDER BY created_at DESC LIMIT 1",
                (owner, current_version()),
            ).fetchone()
        return str(row[0]) if row else None
