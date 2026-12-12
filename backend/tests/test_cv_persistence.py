"""The CV stays until the candidate replaces or deletes it (local PostgreSQL behind memory).

A fake repository keeps the rows as JSON text, like the JSONB columns, so the round trip
through serialisation is tested without a database. The real PostgreSQL repository is
tested only when CAREERMATCH_TEST_DATABASE_URL points to a disposable database.
"""

import json
import os
import time

import pytest
from fastapi.testclient import TestClient
from test_ats import EXTRACTION, LINES

from app.core.config import Settings
from app.documents.layout import LayoutLine
from app.extraction.models import LlmExtraction
from app.extraction.store import PersistentStore
from app.main import create_app
from app.persistence.cv_repository import PostgresCvRepository, current_version

Lines = dict[str, LayoutLine]


class JsonRepository:
    def __init__(self, broken: bool = False) -> None:
        self.rows: dict[str, tuple[str, str, str]] = {}
        self.owners: dict[str, str] = {}
        self.broken = broken

    def save(self, document_id: str, extraction: LlmExtraction, lines: Lines, owner: str) -> None:
        if self.broken:
            raise OSError("database down")
        dumped = json.dumps([line.model_dump(mode="json") for line in lines.values()])
        self.delete_owner(owner)  # one CV per account
        self.rows[document_id] = (current_version(), extraction.model_dump_json(), dumped)
        self.owners[document_id] = owner

    def load(self, document_id: str, owner: str) -> tuple[LlmExtraction, Lines] | None:
        if self.broken:
            raise OSError("database down")
        row = self.rows.get(document_id)
        if row is None or row[0] != current_version() or self.owners[document_id] != owner:
            return None
        lines = [LayoutLine.model_validate(item) for item in json.loads(row[2])]
        return LlmExtraction.model_validate_json(row[1]), {line.id: line for line in lines}

    def delete(self, document_id: str, owner: str) -> bool:
        if self.owners.get(document_id) != owner:
            return False
        del self.owners[document_id]
        return self.rows.pop(document_id, None) is not None

    def delete_owner(self, owner: str) -> None:
        for document_id in [k for k, v in self.owners.items() if v == owner]:
            self.delete(document_id, owner)

    def latest(self, owner: str) -> str | None:
        return next((k for k, v in reversed(self.owners.items()) if v == owner), None)


def lines() -> Lines:
    return {line.id: line for line in LINES}


def test_cv_survives_the_memory_expiry_and_a_restart() -> None:
    repository = JsonRepository()
    store = PersistentStore[LlmExtraction](16, 0.01, repository)
    cv_id = store.put(EXTRACTION, lines())
    time.sleep(0.05)  # memory entry expired
    restarted = PersistentStore[LlmExtraction](16, 1800, repository)  # empty memory
    for current in (store, restarted):
        stored = current.get(cv_id)
        assert stored is not None
        assert stored.value.profile == EXTRACTION.profile
        assert set(stored.lines) == set(lines())


def test_delete_forgets_the_cv_everywhere() -> None:
    repository = JsonRepository()
    store = PersistentStore[LlmExtraction](16, 1800, repository)
    cv_id = store.put(EXTRACTION, lines())
    assert store.delete(cv_id) and repository.rows == {}
    assert store.get(cv_id) is None and not store.delete(cv_id)


def test_an_outdated_row_is_ignored_not_misread() -> None:
    repository = JsonRepository()
    store = PersistentStore[LlmExtraction](16, 1800, repository)
    cv_id = store.put(EXTRACTION, lines())
    version, extraction, saved = repository.rows[cv_id]
    repository.rows[cv_id] = ("old-method/3.0", extraction, saved)
    assert PersistentStore[LlmExtraction](16, 1800, repository).get(cv_id) is None


def test_database_down_keeps_the_upload_usable_and_says_it_is_not_kept() -> None:
    store = PersistentStore[LlmExtraction](16, 1800, JsonRepository(broken=True))
    cv_id = store.put(EXTRACTION, lines())
    assert store.get(cv_id) is not None and store.durable is False


def test_api_reopens_then_deletes_the_saved_cv() -> None:
    app = create_app(Settings(web_dir=None))
    app.state.analyses = PersistentStore[LlmExtraction](16, 1800, JsonRepository())
    with TestClient(app) as client:
        cv_id = app.state.analyses.put(EXTRACTION, lines())
        reopened = client.get(f"/api/v1/cv/{cv_id}")
        assert reopened.status_code == 200
        body = reopened.json()
        assert body["document_id"] == cv_id and body["kept"] is True
        assert reopened.headers["cache-control"] == "no-store"
        assert client.delete(f"/api/v1/cv/{cv_id}").status_code == 204
        missing = client.get(f"/api/v1/cv/{cv_id}")
        assert missing.status_code == 404 and missing.json()["detail"]["code"] == "unknown_cv"
        assert client.delete(f"/api/v1/cv/{cv_id}").status_code == 404


def test_without_database_the_cv_is_not_announced_as_kept() -> None:
    with TestClient(create_app(Settings(web_dir=None))) as client:
        app = client.app
        cv_id = app.state.analyses.put(EXTRACTION, lines())  # type: ignore[attr-defined]
        assert client.get(f"/api/v1/cv/{cv_id}").json()["kept"] is False


@pytest.mark.skipif(
    not os.environ.get("CAREERMATCH_TEST_DATABASE_URL"),
    reason="needs a disposable PostgreSQL (CAREERMATCH_TEST_DATABASE_URL)",
)
def test_postgres_round_trip() -> None:
    repository = PostgresCvRepository(os.environ["CAREERMATCH_TEST_DATABASE_URL"])
    store = PersistentStore[LlmExtraction](16, 1800, repository)
    cv_id = store.put(EXTRACTION, lines())
    found = repository.load(cv_id, "local")
    assert found is not None and found[0].profile == EXTRACTION.profile
    assert repository.load(cv_id, "someone-else") is None
    assert repository.latest("local") == cv_id
    assert repository.delete(cv_id, "local") and repository.load(cv_id, "local") is None


def test_one_cv_per_account_and_no_access_from_another_account() -> None:
    repository = JsonRepository()
    store = PersistentStore[LlmExtraction](16, 1800, repository)
    first = store.put(EXTRACTION, lines(), owner="alice")
    other = store.put(EXTRACTION, lines(), owner="bob")
    second = store.put(EXTRACTION, lines(), owner="alice")
    assert store.get(first, "alice") is None and first not in repository.rows  # replaced
    assert store.get(second, "alice") is not None and store.latest("alice") == second
    assert store.get(second, "bob") is None and not store.delete(second, "bob")
    store.delete_owner("alice")
    assert store.latest("alice") is None and store.get(other, "bob") is not None
