import logging
import threading
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.ats import router as ats_router
from app.api.auth import limiters
from app.api.auth import router as auth_router
from app.api.cv import router as cv_router
from app.api.cvtex import router as cvtex_router
from app.api.documents import router as documents_router
from app.api.health import router
from app.api.match import MatchAnalysis
from app.api.match import router as match_router
from app.api.me import router as me_router
from app.api.offers import router as offers_router
from app.api.search import router as search_router
from app.api.semantic import router as semantic_router
from app.api.subjects import router as subjects_router
from app.auth.deps import COOKIE, current_user
from app.auth.repository import AccountStoreUnavailable, MemoryAccounts, PostgresAccounts
from app.auth.service import AuthService
from app.cache import backends_from_settings
from app.core.config import Settings
from app.core.logging import configure_logging
from app.core.upload_limits import DocumentUploadLimits
from app.documents.vision import OllamaVision
from app.extraction.models import LlmExtraction
from app.extraction.store import AnalysisStore, PersistentStore
from app.llm.routing import router_from_settings
from app.matching.skill_judge import SkillJudge, load_weights
from app.matching.taxonomy import is_known_name
from app.offers import nlp as offer_nlp
from app.offers.models import OfferExtraction
from app.persistence.cv_repository import PostgresCvRepository
from app.search.agent import prepare_offer
from app.search.catalog import MemoryCatalog, PostgresCatalog, catalog_version
from app.search.ingestion import Activity, IngestionWorker, ModelActivityMiddleware
from app.search.keejob import Keejob
from app.search.models import SourceOffer
from app.search.pfebooks import PfeBooks
from app.security.http import SameOriginCheck, SecurityHeaders
from app.semantic.embeddings import OllamaEmbedder
from app.web import SiteFiles


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        configure_logging(settings.log_level)
        logger = logging.getLogger("careermatch")
        if settings.offer_nlp_model and settings.offer_nlp_warm_up:
            # spaCy loads in the background: the first offer does not pay the 7-9 s.
            threading.Thread(target=offer_nlp.warm_up, name="offer-nlp", daemon=True).start()
        application.state.ready = True
        logger.info("application_started")
        worker = application.state.ingestion
        if worker is not None:
            worker.start()
        try:
            yield
        finally:
            if worker is not None:
                worker.close()
            application.state.ready = False
            logger.info("application_stopped")

    offer_nlp.configure(settings.offer_nlp_model)
    application = FastAPI(title="CareerMatch AI", version="0.1.0", lifespan=lifespan)
    application.state.ready = False
    application.state.settings = settings
    caches = backends_from_settings(settings)
    application.state.caches = caches
    application.state.llm = router_from_settings(settings, caches)
    application.state.embedder = OllamaEmbedder(
        settings.ollama_url,
        settings.embedding_model,
        settings.embedding_timeout_seconds,
        cache=caches.cache(
            f"emb:v1:{settings.embedding_model}",
            settings.embedding_cache_entries,
            public_disk=True,
        ),
        public=is_known_name,  # only shipped taxonomy names may reach the disk tier
    )
    weights = load_weights() if settings.skill_judge_enabled else None
    application.state.skill_judge = (
        SkillJudge(application.state.embedder, weights) if weights is not None else None
    )
    application.state.pfebooks = PfeBooks(
        settings.pfebooks_timeout_seconds,
        cache=caches.cache("src:pfebooks:v1", 64),  # memory + Redis 1 h, never disk
        max_characters=settings.offer_max_characters,
    )
    application.state.keejob = Keejob(
        settings.pfebooks_timeout_seconds,
        cache=caches.cache("src:keejob:v1", 16),  # memory + Redis 1 h, never disk
        max_characters=settings.offer_max_characters,
    )
    version = catalog_version(settings.ollama_model)
    application.state.catalog = (
        PostgresCatalog(settings.database_url, version, settings.catalog_retention_days)
        if settings.database_url
        else MemoryCatalog(version, settings.catalog_retention_days)
    )
    application.state.activity = Activity()
    application.state.ingestion = None
    if settings.catalog_ingestion:
        state = application.state

        def prepare(offer: SourceOffer) -> tuple[OfferExtraction | None, str | None]:
            extraction = prepare_offer(
                offer.text,
                state.llm,
                state.skill_judge,
                1,
                roles=settings.offer_role_agent,
                review=settings.offer_review_agent,
            )
            if extraction.status == "unavailable":
                return None, None
            logo = offer.logo if offer.source == "keejob" else state.pfebooks.logo(offer.url)
            return extraction, logo

        application.state.ingestion = IngestionWorker(
            application.state.catalog,
            prepare,
            application.state.pfebooks,
            [application.state.keejob],
            application.state.activity,
            feed_seconds=settings.catalog_feed_seconds,
        )
    application.state.vision = (
        OllamaVision(settings.ollama_url, settings.vision_model, settings.vision_timeout_seconds)
        if settings.vision_model
        else None
    )
    application.state.analyses = (
        PersistentStore[LlmExtraction](
            settings.result_store_entries,
            settings.result_store_ttl_seconds,
            PostgresCvRepository(settings.database_url),
        )
        if settings.database_url
        else AnalysisStore[LlmExtraction](
            settings.result_store_entries, settings.result_store_ttl_seconds
        )
    )
    application.state.offers = AnalysisStore[OfferExtraction](
        settings.result_store_entries, settings.result_store_ttl_seconds
    )
    application.state.matches = AnalysisStore[MatchAnalysis](
        settings.result_store_entries, settings.result_store_ttl_seconds
    )
    application.state.auth = AuthService(
        PostgresAccounts(settings.database_url) if settings.database_url else MemoryAccounts(),
        settings.session_hours,
        settings.remember_days,
    )
    application.state.limits = limiters()

    @application.exception_handler(AccountStoreUnavailable)
    async def accounts_down(request: Request, error: AccountStoreUnavailable) -> JSONResponse:
        logging.getLogger("careermatch").warning("account_store_unavailable")
        return JSONResponse(
            {"detail": {"code": "accounts_unavailable", "message": "Service indisponible."}},
            status_code=503,
        )

    application.add_middleware(ModelActivityMiddleware, activity=application.state.activity)
    application.add_middleware(
        DocumentUploadLimits,
        max_bytes=settings.pdf_max_bytes + 65536,
        timeout=settings.upload_timeout_seconds,
        max_concurrent=settings.pdf_max_concurrent,
        larger={"/api/v1/subjects/documents": settings.subject_pdf_max_bytes + 65536},
    )
    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,  # the Vite dev site (another port) sends the session cookie
        allow_methods=["GET", "POST", "PUT", "DELETE"],
        allow_headers=["Accept", "Content-Type", "Authorization"],
    )
    # Outermost last: headers on every answer, CSRF check before any route runs.
    application.add_middleware(SameOriginCheck, cookie=COOKIE, allowed=settings.cors_origins)
    application.add_middleware(SecurityHeaders)
    application.include_router(router)
    application.include_router(auth_router)
    signed_in = [Depends(current_user)]  # every feature needs an account (docs/AUTH.md)
    for business in (
        me_router,
        documents_router,
        cv_router,
        offers_router,
        match_router,
        ats_router,
        semantic_router,
        search_router,
        cvtex_router,
        subjects_router,
    ):
        application.include_router(business, dependencies=signed_in)
    if settings.web_dir and Path(settings.web_dir).is_dir():
        # Mounted last: every /api route above keeps priority. Same origin, no CORS needed.
        application.mount("/", SiteFiles(directory=settings.web_dir, html=True), name="web")
    return application


app = create_app()
