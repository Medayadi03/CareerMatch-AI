"""Background ingestion of public offers into the catalogue (user's choice 2026-12-12).

One daemon thread inside the backend (no separate service: a single local GPU, one queue).
- Feeds the queue: every `feed_seconds`, the latest pfebooks.com offers and the keejob.com
  internship pool (the same polite reads as the search: 1 request/s, 1 h cache); the
  searches also enqueue the relevant offers they could not analyse, with a higher priority.
- Drains the queue one offer at a time: verified extraction + skill judge (no CV involved),
  saved in the catalogue with the company logo. Uses one model slot, never the second.
- Gives way to the candidate: while a search, an analysis or an upload is running
  (`Activity`), it waits; an offer already being extracted finishes (about 25 s).
- Ollama unavailable: the offer counts one failed attempt and the worker rests a minute.
"""

import logging
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from threading import Event, Lock, Thread
from typing import Any

from app.offers.models import OfferExtraction
from app.search.catalog import Catalog
from app.search.keejob import Keejob
from app.search.models import SourceOffer
from app.search.pfebooks import PfeBooks, SourceError

log = logging.getLogger("careermatch.ingestion")

LATEST_FETCH = 200  # one RSS request returns them all (measured 0.6 MB, 1.5 s)
LATEST_PRIORITY = 0.1  # below any offer a search found relevant (quick ranking > 0)


class Activity:
    """How many candidate requests are using the model right now."""

    def __init__(self) -> None:
        self._count = 0
        self._lock = Lock()

    @property
    def active(self) -> bool:
        with self._lock:
            return self._count > 0

    @contextmanager
    def using_model(self) -> Iterator[None]:
        with self._lock:
            self._count += 1
        try:
            yield
        finally:
            with self._lock:
                self._count -= 1


Prepare = Callable[[SourceOffer], tuple[OfferExtraction | None, str | None]]


class IngestionWorker:
    def __init__(
        self,
        catalog: Catalog,
        prepare: Prepare,
        source: PfeBooks,
        pools: Sequence[Keejob],
        activity: Activity,
        feed_seconds: float = 3600,
        idle_seconds: float = 30,
        cooldown_seconds: float = 60,
    ) -> None:
        """`prepare(offer)` -> (extraction or None when the model was unavailable, logo)."""
        self.catalog = catalog
        self.prepare = prepare
        self.source = source
        self.pools = pools
        self.activity = activity
        self.feed_seconds = feed_seconds
        self.idle_seconds = idle_seconds
        # the page analyses offers one after the other after a search: wait for a quiet
        # minute instead of slipping an extraction between two of them
        self.cooldown_seconds = cooldown_seconds
        self.last_active = float("-inf")
        self.next_feed = 0.0
        self.stop = Event()
        self.extracted = 0
        self._thread: Thread | None = None

    def feed(self) -> int:
        """Queue the latest offers of every source (network only, no model)."""
        offers: list[SourceOffer] = []
        try:
            offers += self.source.search("", "Tunisie", LATEST_FETCH)[0]
        except SourceError as error:
            log.warning("ingestion_feed_failed source=pfebooks error=%s", error)
        for pool in self.pools:
            try:
                offers += pool.pool()[0]
            except SourceError as error:
                log.warning("ingestion_feed_failed source=%s error=%s", pool.name, error)
        self.catalog.enqueue([(offer, LATEST_PRIORITY) for offer in offers])
        removed = self.catalog.purge()
        log.info("ingestion_feed queued=%d purged=%d", len(offers), removed)
        return len(offers)

    def step(self) -> bool:
        """One unit of work. False when there was nothing to do (or the candidate is busy)."""
        if self.activity.active:
            self.last_active = time.monotonic()
            return False
        if time.monotonic() - self.last_active < self.cooldown_seconds:
            return False
        if time.monotonic() >= self.next_feed:
            self.next_feed = time.monotonic() + self.feed_seconds
            self.feed()
        offer = self.catalog.next_pending()
        if offer is None or self.activity.active:
            return False
        extraction, logo = self.prepare(offer)
        if extraction is None:
            self.catalog.fail(offer)
            self.stop.wait(60)  # the model is unavailable: rest instead of burning attempts
            return True
        self.catalog.save(offer.model_copy(update={"logo": logo or offer.logo}), extraction)
        self.extracted += 1
        return True

    def run(self) -> None:
        log.info("ingestion_started")
        while not self.stop.is_set():
            try:
                worked = self.step()
            except Exception as error:  # noqa: BLE001 - survive one bad offer or DB hiccup
                log.warning("ingestion_step_failed error=%s: %s", type(error).__name__, error)
                worked = False
            if not worked:
                self.stop.wait(2 if self.activity.active else self.idle_seconds)
        log.info("ingestion_stopped extracted=%d", self.extracted)

    def start(self) -> None:
        self._thread = Thread(target=self.run, name="offer-ingestion", daemon=True)
        self._thread.start()

    def close(self) -> None:
        self.stop.set()


QUIET_PREFIXES = ("/api/v1/auth", "/api/v1/me", "/api/v1/search/warm")


class ModelActivityMiddleware:
    """Pure ASGI: every POST under /api/v1 (CV, offer, match, search...) counts as the
    candidate using the model until its answer is fully sent (streams included), so the
    ingestion worker waits. Account and warm-up requests do not use the model."""

    def __init__(self, app: Any, activity: Activity) -> None:
        self.app = app
        self.activity = activity

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        path = str(scope.get("path", ""))
        uses_model = (
            scope.get("type") == "http"
            and scope.get("method") == "POST"
            and path.startswith("/api/v1/")
            and not path.startswith(QUIET_PREFIXES)
        )
        if not uses_model:
            await self.app(scope, receive, send)
            return
        with self.activity.using_model():
            await self.app(scope, receive, send)
