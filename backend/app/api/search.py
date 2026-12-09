"""Internship search agent: POST /api/v1/search/internships {cv_id, query?, location}.

Runs the LangGraph agent (app/search/agent.py) on the CV already analysed: pfebooks.com
offers, quick ranking, then the Offer-page analysis for the top N, plus a LinkedIn search
link. Without a query: spontaneous search for the CV profile. `/internships/stream` sends
the same run as NDJSON events (one JSON object per line) so the page fills in offer by
offer. One search at a time (one local GPU); nothing is stored.
"""

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import StreamingResponse
from starlette.concurrency import iterate_in_threadpool, run_in_threadpool

from app.extraction.models import CandidateProfile, LlmExtraction
from app.extraction.store import AnalysisStore
from app.search.agent import run_search, stream_search
from app.search.models import SearchRequest, SearchResponse

router = APIRouter(prefix="/api/v1/search", tags=["search"])
_running = asyncio.Lock()


def _error(status: int, code: str, message: str) -> HTTPException:
    return HTTPException(status_code=status, detail={"code": code, "message": message})


def _cv(request: Request, cv_id: str) -> CandidateProfile:
    cvs: AnalysisStore[LlmExtraction] = request.app.state.analyses
    cv = cvs.get(cv_id)
    if cv is None:
        raise _error(404, "unknown_cv", "CV inconnu ou expiré : relancez l'analyse du CV.")
    if _running.locked():
        raise _error(429, "search_running", "Une recherche est déjà en cours : patientez.")
    return cv.value.profile


def _arguments(request: Request, body: SearchRequest, cv: CandidateProfile) -> tuple[Any, ...]:
    state, settings = request.app.state, request.app.state.settings
    return (
        cv,
        body.query,
        body.location,
        state.pfebooks,
        state.llm,
        state.skill_judge,
        settings.search_analyse_top,
        settings.llm_max_parallel,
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
    await _running.acquire()

    async def events() -> AsyncIterator[str]:
        try:
            async for event in iterate_in_threadpool(stream_search(*_arguments(request, body, cv))):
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
    async with _running:
        result = await run_in_threadpool(run_search, *_arguments(request, body, cv))
    response.headers["Cache-Control"] = "no-store"
    return result
