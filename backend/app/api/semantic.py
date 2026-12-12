"""Semantic matching (3.2) on analyses already in memory (no re-extraction).

POST /api/v1/semantic         {cv_id, offer_id} -> evidence per requirement, transferable skills
POST /api/v1/semantic/search  {cv_id, query}    -> hybrid search in the CV, scores explained
"""

from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from app.auth.deps import owner
from app.extraction.models import LlmExtraction
from app.extraction.store import AnalysisStore
from app.matching.matcher import match
from app.offers.models import OfferExtraction
from app.semantic.embeddings import Embedder, EmbeddingError
from app.semantic.engine import search_cv, semantic_report
from app.semantic.models import SearchResult, SemanticReport

router = APIRouter(prefix="/api/v1/semantic", tags=["semantic"])
UNAVAILABLE: dict[int | str, dict[str, Any]] = {
    503: {"description": "Modèle d'embeddings indisponible (Ollama, bge-m3)"}
}


class SemanticRequest(BaseModel):
    cv_id: str = Field(description="`document_id` returned by /cv/extract")
    offer_id: str = Field(description="`offer_id` returned by /offers/extract")


class SearchRequest(BaseModel):
    cv_id: str
    query: str = Field(min_length=2, max_length=200)


def _error(status: int, code: str, message: str) -> HTTPException:
    return HTTPException(status, detail={"code": code, "message": message})


def _cv(request: Request, cv_id: str) -> LlmExtraction:
    cvs: AnalysisStore[LlmExtraction] = request.app.state.analyses
    stored = cvs.get(cv_id, owner(request))
    if stored is None:
        raise _error(404, "unknown_cv", "CV inconnu ou expiré : relancez /cv/extract.")
    return stored.value


@router.post(
    "",
    response_model=SemanticReport,
    response_model_exclude_none=True,
    summary="Matching sémantique : preuves par exigence, ESCO, compétences transférables",
    description=(
        "Pour chaque exigence technique : concept ESCO, recherche hybride BM25 + embeddings "
        "bge-m3 dans les passages du CV (fusion RRF, reranking expliqué), statut confirmé / "
        "preuve possible / aucune preuve, compétences transférables. Le score déterministe "
        "n'est pas modifié. Embeddings locaux (Ollama), 0 token de LLM."
    ),
    responses={404: {"description": "CV ou offre inconnu"}, **UNAVAILABLE},
)
async def semantic_route(
    request: Request, response: Response, body: SemanticRequest
) -> SemanticReport:
    cv = _cv(request, body.cv_id)
    offers: AnalysisStore[OfferExtraction] = request.app.state.offers
    offer = offers.get(body.offer_id, owner(request))
    if offer is None:
        raise _error(404, "unknown_offer", "Offre inconnue ou expirée : relancez /offers/extract.")
    embedder: Embedder = request.app.state.embedder
    report = match(offer.value.profile, cv.profile)
    try:
        result = await run_in_threadpool(
            semantic_report, cv.profile, offer.value.profile, report, embedder
        )
    except EmbeddingError as error:
        raise _error(503, str(error), "Modèle d'embeddings indisponible (bge-m3).") from None
    response.headers["Cache-Control"] = "no-store"
    return result


@router.post(
    "/search",
    response_model=SearchResult,
    response_model_exclude_none=True,
    summary="Rechercher dans le CV par le sens (BM25 + embeddings)",
    responses={404: {"description": "CV inconnu"}, **UNAVAILABLE},
)
async def search_route(request: Request, response: Response, body: SearchRequest) -> SearchResult:
    cv = _cv(request, body.cv_id)
    embedder: Embedder = request.app.state.embedder
    try:
        result = await run_in_threadpool(search_cv, cv.profile, body.query.strip(), embedder)
    except EmbeddingError as error:
        raise _error(503, str(error), "Modèle d'embeddings indisponible (bge-m3).") from None
    response.headers["Cache-Control"] = "no-store"
    return result
