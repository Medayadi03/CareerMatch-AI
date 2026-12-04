import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.api.ats import router as ats_router
from app.api.cv import router as cv_router
from app.api.documents import router as documents_router
from app.api.health import router
from app.api.match import MatchAnalysis
from app.api.match import router as match_router
from app.api.offers import router as offers_router
from app.core.config import Settings
from app.core.logging import configure_logging
from app.core.upload_limits import DocumentUploadLimits
from app.extraction.models import LlmExtraction
from app.extraction.store import AnalysisStore
from app.llm.routing import router_from_settings
from app.offers.models import OfferExtraction


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        configure_logging(settings.log_level)
        logger = logging.getLogger("careermatch")
        application.state.ready = True
        logger.info("application_started")
        try:
            yield
        finally:
            application.state.ready = False
            logger.info("application_stopped")

    application = FastAPI(title="CareerMatch AI", version="0.1.0", lifespan=lifespan)
    application.state.ready = False
    application.state.settings = settings
    application.state.llm = router_from_settings(settings)
    application.state.analyses = AnalysisStore[LlmExtraction](
        settings.result_store_entries, settings.result_store_ttl_seconds
    )
    application.state.offers = AnalysisStore[OfferExtraction](
        settings.result_store_entries, settings.result_store_ttl_seconds
    )
    application.state.matches = AnalysisStore[MatchAnalysis](
        settings.result_store_entries, settings.result_store_ttl_seconds
    )
    application.add_middleware(
        DocumentUploadLimits,
        max_bytes=settings.pdf_max_bytes + 65536,
        timeout=settings.upload_timeout_seconds,
        max_concurrent=settings.pdf_max_concurrent,
    )
    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST"],
        allow_headers=["Accept", "Content-Type"],
    )
    application.include_router(router)
    application.include_router(documents_router)
    application.include_router(cv_router)
    application.include_router(offers_router)
    application.include_router(match_router)
    application.include_router(ats_router)
    if settings.web_dir and Path(settings.web_dir).is_dir():
        # Mounted last: every /api route above keeps priority. Same origin, no CORS needed.
        application.mount("/", StaticFiles(directory=settings.web_dir, html=True), name="web")
    return application


app = create_app()
