"""Catalogue of public offers, background ingestion, spare keywords, wider collection."""

from typing import Any

from fastapi.testclient import TestClient
from test_search import OFFERS, FakeSource, Model, cv, offer, router

from app.core.config import Settings
from app.llm.gateway import LlmGateway
from app.llm.routing import CascadeRouter
from app.llm.types import Completion, CompletionRequest
from app.main import create_app
from app.offers.models import OfferExtraction
from app.search.agent import (
    MIN_YIELD,
    SOURCE_FETCH,
    prepare_offer,
    run_search,
    stream_search,
    summarise,
)
from app.search.catalog import MAX_ATTEMPTS, MemoryCatalog
from app.search.ingestion import LATEST_PRIORITY, Activity, IngestionWorker
from app.search.models import SourceOffer
from app.search.pfebooks import PfeBooks
from app.search.profile import read_cv


class CountingModel(Model):
    def __init__(self) -> None:
        self.requests = 0

    def complete(self, request: CompletionRequest) -> Completion:
        self.requests += 1
        return super().complete(request)


def counting_router() -> tuple[CascadeRouter, CountingModel]:
    model = CountingModel()
    return CascadeRouter([LlmGateway(model, "fake")]), model


def extraction(text: str) -> OfferExtraction:
    return prepare_offer(text, router(), None, 1)


BACKEND = OFFERS[1]


def test_an_offer_is_reused_only_for_the_same_text_and_version() -> None:
    catalog = MemoryCatalog("v1")
    catalog.save(BACKEND, extraction(BACKEND.text))
    assert set(catalog.ready([BACKEND])) == {BACKEND.url}
    edited = BACKEND.model_copy(update={"text": BACKEND.text + "\n- Kubernetes"})
    assert catalog.ready([edited]) == {}  # the source changed the text: extracted again
    assert MemoryCatalog("v2").ready([BACKEND]) == {}
    other = MemoryCatalog("v2")
    other._entries = catalog._entries  # same rows, newer prompt or model
    assert other.ready([BACKEND]) == {} and other.next_pending() == BACKEND


def test_the_queue_serves_the_most_relevant_offer_first_and_drops_repeated_failures() -> None:
    catalog = MemoryCatalog("v1")
    low, high = OFFERS[0], OFFERS[2]
    catalog.enqueue([(low, LATEST_PRIORITY), (high, 4.0)])
    assert catalog.next_pending() == high
    for _ in range(MAX_ATTEMPTS):
        catalog.fail(high)
    assert catalog.next_pending() == low
    assert catalog.counts() == {"ready": 0, "pending": 1, "failed": 1}


def test_a_catalogued_offer_is_scored_without_the_llm() -> None:
    catalog = MemoryCatalog("v1")
    first, model = counting_router()
    verdict = summarise(BACKEND.text, cv(), first, None, 1, catalog, BACKEND)
    assert model.requests > 0 and set(catalog.ready([BACKEND])) == {BACKEND.url}
    again, fresh = counting_router()  # empty LLM cache: only the catalogue can answer
    second = summarise(BACKEND.text, cv(), again, None, 1, catalog, BACKEND)
    assert fresh.requests == 0
    assert second.model_copy(update={"elapsed_ms": 0}) == verdict.model_copy(
        update={"elapsed_ms": 0}
    )


def test_the_search_scores_catalogued_offers_at_once_and_queues_the_others() -> None:
    catalog = MemoryCatalog("v1")
    catalog.save(BACKEND, extraction(BACKEND.text))
    many = [*OFFERS, *(offer(f"api-{i}", "- Python\n- FastAPI") for i in range(3))]
    llm, model = counting_router()
    events = list(
        stream_search(cv(), "Python", "Tunisie", FakeSource(many), llm, None, 1, 1, catalog=catalog)
    )
    candidates = next(e for e in events if e["type"] == "candidates")
    scored = [h for h in candidates["hits"] if h["analysis"]]
    assert [h["offer"]["title"] for h in scored] == ["backend"]  # with the candidates, no LLM
    assert len(candidates["queued"]) == 1  # one new offer for the LLM (analyse_top = 1)
    result = events[-1]["result"]
    assert result.analysed == 2 and model.requests > 0
    # the analysed offer joins the catalogue, the 3 relevant ones left over wait for the
    # background worker; 'comptable' (names nothing of the CV) never
    assert catalog.counts() == {"ready": 2, "pending": 3, "failed": 0}
    assert all("comptable" not in h.offer.title for h in result.hits)


class Yields(FakeSource):
    """pfebooks.com answering differently for each keyword."""

    def __init__(self, by_keyword: dict[str, list[SourceOffer]]) -> None:
        super().__init__([])
        self.by_keyword = by_keyword

    def search(
        self, keywords: str, location: str, count: int = 30
    ) -> tuple[list[SourceOffer], bool]:
        self.requests.append((keywords, count))
        return self.by_keyword.get(keywords, []), False


def test_a_keyword_finding_too_few_offers_is_completed_by_a_spare() -> None:
    profile = cv()
    interests = read_cv(profile)
    assert interests.spares, "the synthetic CV must have a spare keyword"
    rare = interests.keywords[-1]
    plenty = [offer(f"o{i}", "- Python\n- FastAPI") for i in range(MIN_YIELD)]
    answers = {k: plenty for k in ["", *interests.keywords] if k != rare}
    source = Yields(answers | {rare: plenty[:1]})
    result = run_search(profile, None, "Tunisie", source, router(), None, 1)
    spare = interests.spares[0]
    assert source.requests[-1] == (spare, SOURCE_FETCH)  # every request asks for everything
    assert result.interests is not None and spare in result.interests.keywords
    assert "trop peu" in result.steps[1].detail


class Feed(PfeBooks):
    def __init__(self) -> None:
        super().__init__()

    def search(
        self, keywords: str, location: str, count: int = 30
    ) -> tuple[list[SourceOffer], bool]:
        return OFFERS, False


def test_the_worker_feeds_the_queue_extracts_and_gives_way_to_the_candidate() -> None:
    catalog = MemoryCatalog("v1")
    activity = Activity()
    calls: list[str] = []

    def prepare(item: SourceOffer) -> tuple[OfferExtraction | None, str | None]:
        calls.append(item.title)
        return extraction(item.text), "https://pfebooks.com/wp-content/uploads/logo.png"

    worker = IngestionWorker(catalog, prepare, Feed(), [], activity, cooldown_seconds=0)
    with activity.using_model():
        assert worker.step() is False and calls == []  # a candidate is using the model
    patient = IngestionWorker(catalog, prepare, Feed(), [], activity, cooldown_seconds=60)
    with activity.using_model():
        patient.step()
    assert patient.step() is False and calls == []  # a quiet minute first
    assert worker.step() is True  # feed (3 latest offers), then one extraction
    assert len(calls) == 1 and catalog.counts() == {"ready": 1, "pending": 2, "failed": 0}
    while worker.step():
        pass
    assert catalog.counts()["ready"] == 3
    (ready,) = catalog.ready([BACKEND]).values()
    assert ready.logo and ready.logo.startswith("https://pfebooks.com/wp-content/uploads/")


def test_an_unavailable_model_counts_a_failed_attempt() -> None:
    catalog = MemoryCatalog("v1")
    catalog.enqueue([(BACKEND, 1.0)])
    worker = IngestionWorker(catalog, lambda _: (None, None), Feed(), [], Activity())
    worker.next_feed = float("inf")
    worker.stop.set()  # no 60 s rest in a test
    assert worker.step() is True
    assert catalog._entries[BACKEND.url].attempts == 1


def test_model_requests_pause_the_worker_and_the_catalogue_is_reported() -> None:
    app = create_app(Settings())
    seen: list[bool] = []
    original: Any = app.state.catalog.counts

    def counts() -> dict[str, int]:
        seen.append(app.state.activity.active)
        result: dict[str, int] = original()
        return result

    app.state.catalog.counts = counts
    with TestClient(app) as client:
        answer = client.get("/api/v1/search/catalog").json()
        assert answer == {"ready": 0, "pending": 0, "failed": 0, "ingestion": False}
        assert seen == [False]  # a GET does not use the model
        assert not app.state.activity.active
