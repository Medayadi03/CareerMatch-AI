"""Internship search agent: POST /api/v1/search/internships {cv_id, query?, location}.

Runs the LangGraph agent (app/search/agent.py) on the CV already analysed: pfebooks.com
offers, quick ranking, then the Offer-page analysis for the top N, plus a LinkedIn search
link. Without a query: spontaneous search for the CV profile. `/internships/stream` sends
the same run as NDJSON events (one JSON object per line) so the page fills in offer by
offer. One search at a time (one local GPU); nothing is stored. Offers the account
applied to (app/api/me.py) are excluded on the server, whatever the page sends.
"""

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import StreamingResponse
from starlette.concurrency import iterate_in_threadpool, run_in_threadpool

from app.api.me import excluded_urls
from app.auth.deps import owner
from app.extraction.models import CandidateProfile, LlmExtraction
from app.extraction.store import AnalysisStore
from app.search.agent import run_search, stream_search, summarise
from app.search.keejob import LISTING as KEEJOB_PAGES
from app.search.keejob import LOGO_PREFIX as KEEJOB_LOGOS
from app.search.models import (
    AnalysedOffer,
    ImportedOffer,
    OfferToAnalyse,
    OfferVerdict,
    SearchRequest,
    SearchResponse,
)
from app.search.pfebooks import ALLOWED_PAGE as PFEBOOKS_PAGES
from app.search.profile import CvInterests, read_cv

router = APIRouter(prefix="/api/v1/search", tags=["search"])
_running = asyncio.Lock()


def _error(status: int, code: str, message: str) -> HTTPException:
    return HTTPException(status_code=status, detail={"code": code, "message": message})


def _profile(request: Request, cv_id: str) -> CandidateProfile:
    cvs: AnalysisStore[LlmExtraction] = request.app.state.analyses
    cv = cvs.get(cv_id, owner(request))
    if cv is None:
        raise _error(404, "unknown_cv", "CV inconnu ou expiré : relancez l'analyse du CV.")
    return cv.value.profile


def _cv(request: Request, cv_id: str) -> CandidateProfile:
    profile = _profile(request, cv_id)
    if _running.locked():
        raise _error(429, "search_running", "Une recherche est déjà en cours : patientez.")
    return profile


def _arguments(request: Request, body: SearchRequest, cv: CandidateProfile) -> tuple[Any, ...]:
    state, settings = request.app.state, request.app.state.settings
    return (
        cv,
        body.query,
        body.location,
        state.pfebooks,
        state.llm,
        state.skill_judge,
        min(body.analyse, settings.search_analyse_max),
        settings.llm_max_parallel,
        [state.keejob],
        frozenset(body.exclude) | excluded_urls(request),  # applied: never again
    )


def _line(event: dict[str, Any]) -> str:
    if event["type"] == "done":
        event = {"type": "done", "result": event["result"].model_dump(mode="json")}
    return json.dumps(event, ensure_ascii=False) + "\n"


@router.post(
    "/internships/stream",
    summary="Même recherche, progression en NDJSON (une offre après l'autre)",
    response_class=StreamingResponse,
)
async def stream_internships(request: Request, body: SearchRequest) -> StreamingResponse:
    cv = _cv(request, body.cv_id)
    arguments = await run_in_threadpool(_arguments, request, body, cv)
    await _running.acquire()

    async def events() -> AsyncIterator[str]:
        try:
            async for event in iterate_in_threadpool(stream_search(*arguments)):
                yield _line(event)
        except Exception as error:  # noqa: BLE001 - reported to the page, never a stack
            yield json.dumps({"type": "error", "message": type(error).__name__}) + "\n"
        finally:
            _running.release()  # also when the page is closed mid-search

    return StreamingResponse(
        events(),
        media_type="application/x-ndjson",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )


@router.post(
    "/internships",
    response_model=SearchResponse,
    summary="Chercher des stages (pfebooks.com) et les comparer au CV",
)
async def search_internships(
    request: Request, response: Response, body: SearchRequest
) -> SearchResponse:
    cv = _cv(request, body.cv_id)
    arguments = await run_in_threadpool(_arguments, request, body, cv)
    async with _running:
        result = await run_in_threadpool(run_search, *arguments)
    response.headers["Cache-Control"] = "no-store"
    return result


@router.post(
    "/imported",
    response_model=OfferVerdict,
    summary="Analyser une offre importée (LinkedIn, en un clic depuis la page lue)",
    description=(
        "Même analyse que les offres de l'agent (extraction vérifiée, juge, matching). "
        "Le texte vient du navigateur du candidat, sur la page qu'il a ouverte : CareerMatch "
        "ne lit jamais LinkedIn lui-même."
    ),
)
async def analyse_imported(
    request: Request, response: Response, body: ImportedOffer
) -> OfferVerdict:
    profile = _profile(request, body.cv_id)
    company = f"Entreprise : {body.company}" if body.company else None
    text = "\n".join(line for line in (body.title, company, body.text) if line)
    state, settings = request.app.state, request.app.state.settings
    verdict = await run_in_threadpool(
        summarise, text, profile, state.llm, state.skill_judge, settings.llm_max_parallel
    )
    response.headers["Cache-Control"] = "no-store"
    return verdict


@router.post(
    "/offer",
    response_model=AnalysedOffer,
    summary="Analyser une offre de la recherche (remplace une offre déjà postulée)",
    description=(
        "Même analyse que l'agent, pour une offre listée mais pas encore analysée : la page "
        "garde ainsi le nombre d'offres choisi quand le candidat en marque une « postulée ». "
        "Seules les offres de pfebooks.com et keejob.com sont acceptées."
    ),
)
async def analyse_offer(
    request: Request, response: Response, body: OfferToAnalyse
) -> AnalysedOffer:
    profile = _profile(request, body.cv_id)
    offer = body.offer
    allowed = {"pfebooks": PFEBOOKS_PAGES, "keejob": KEEJOB_PAGES}.get(offer.source)
    if allowed is None or not offer.url.startswith(allowed) or len(offer.text) > 20_000:
        raise _error(422, "unknown_offer", "Offre inconnue : relancez la recherche.")
    state, settings = request.app.state, request.app.state.settings
    verdict = await run_in_threadpool(
        summarise, offer.text, profile, state.llm, state.skill_judge, settings.llm_max_parallel
    )
    if offer.source == "keejob":
        logo = offer.logo if offer.logo and offer.logo.startswith(KEEJOB_LOGOS) else None
    else:
        logo = await run_in_threadpool(state.pfebooks.logo, offer.url)
    response.headers["Cache-Control"] = "no-store"
    return AnalysedOffer(analysis=verdict, logo=logo)


@router.get(
    "/interests/{cv_id}",
    response_model=CvInterests,
    summary="Ce que l'agent retient du CV pour chercher (domaines, compétences, mots-clés)",
    description=(
        "Lecture déterministe du CV (sans LLM). Ni identité, ni contacts, ni texte du CV : "
        "seulement les domaines, les compétences qui les prouvent et les mots-clés de recherche."
    ),
)
async def cv_interests(request: Request, response: Response, cv_id: str) -> CvInterests:
    profile = await run_in_threadpool(_profile, request, cv_id)
    response.headers["Cache-Control"] = "no-store"
    return read_cv(profile)
