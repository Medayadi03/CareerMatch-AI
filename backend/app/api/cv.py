"""Two views of one CV extraction.

POST   /api/v1/cv/extract              -> the clean result (what the CV says, one block per item)
GET    /api/v1/cv/{id}                 -> the same result again (the site reopens the saved CV)
GET    /api/v1/cv/{id}/details?ref=... -> backend verification of that same analysis
DELETE /api/v1/cv/{id}                 -> forget the CV (database and memory)
"""

import logging
import time
from typing import Annotated

from fastapi import APIRouter, File, HTTPException, Query, Request, Response, UploadFile
from starlette.concurrency import run_in_threadpool

from app.api.documents import parse_upload
from app.auth.deps import owner
from app.core.config import Settings
from app.documents.layout import inspect_layout
from app.extraction.extractor import extract_with_llm
from app.extraction.models import LlmExtraction
from app.extraction.store import AnalysisStore, PersistentStore
from app.extraction.view import CvDetails, CvResult, UnknownRef, build_details, build_result
from app.llm.routing import CascadeRouter
from app.matching.judging import judge_cv
from app.matching.skill_judge import SkillJudge
from app.search.profile import CvInterests, compare, read_cv

router = APIRouter(prefix="/api/v1/cv", tags=["cv"])
logger = logging.getLogger(__name__)

ERRORS: dict[int | str, dict[str, str]] = {
    413: {"description": "Taille, pages ou texte au-delà des limites"},
    415: {"description": "Type de fichier incorrect"},
    422: {"description": "PDF vide, invalide, protégé ou sans texte"},
    429: {"description": "Trop d'analyses simultanées"},
    504: {"description": "Délai de parsing dépassé"},
}


@router.post(
    "/extract",
    response_model=CvResult,
    response_model_exclude_none=True,
    summary="Résultat clair du CV",
    description=(
        "Sections dans l'ordre du CV ; chaque expérience, projet ou formation est un seul "
        "objet (titre, organisation, lieu, dates, description, technologies). Chaque élément "
        "porte un `ref` à passer à `/details` pour vérifier d'où vient chaque valeur."
    ),
    responses=ERRORS,
)
async def extract_cv(
    request: Request,
    response: Response,
    file: Annotated[UploadFile, File(description="Un CV au format PDF")],
) -> CvResult:
    settings: Settings = request.app.state.settings
    parsed = await parse_upload(request, file, "rules")
    if parsed.extraction_status == "blocked":
        raise HTTPException(
            422, detail={"code": "no_text", "message": "Aucun texte exploitable dans ce PDF."}
        )
    llm: CascadeRouter = request.app.state.llm
    extraction = await run_in_threadpool(
        extract_with_llm,
        parsed.document,
        llm,
        max_parallel=settings.llm_max_parallel,
        prompt_style=settings.llm_prompt_style,
    )
    judge: SkillJudge | None = request.app.state.skill_judge
    if judge is not None:
        removed = await run_in_threadpool(judge_cv, extraction.profile, judge)
        extraction.judged_out = removed or []
    layout = inspect_layout(parsed.document)
    lines = {line.id: line for page in layout.pages for line in page.lines}
    store: AnalysisStore[LlmExtraction] = request.app.state.analyses
    user = owner(request)
    previous = await run_in_threadpool(_interests_of_latest, store, user)
    document_id = store.put(extraction, lines, user)  # the previous version is replaced
    await run_in_threadpool(_remember_change, request, user, previous, extraction, document_id)
    response.headers["Cache-Control"] = "no-store"
    return _result(store, extraction, document_id)


def _interests_of_latest(store: AnalysisStore[LlmExtraction], user: str) -> CvInterests | None:
    """What the search read from the account's CV before this new version."""
    latest = store.latest(user)
    stored = store.get(latest, user) if latest else None
    return read_cv(stored.value.profile) if stored else None


def _remember_change(
    request: Request,
    user: str,
    previous: CvInterests | None,
    extraction: LlmExtraction,
    document_id: str,
) -> None:
    """Keep, under the account, what changed for the search (GET /api/v1/me/cv-change).
    Search terms only: no identity, contact or CV text. Best effort: the CV is saved."""
    change = compare(previous, read_cv(extraction.profile), document_id)
    change.at = int(time.time() * 1000)
    try:
        request.app.state.auth.accounts.put_item(
            user, "cv_change", "last", change.model_dump(mode="json")
        )
    except Exception as error:  # noqa: BLE001 - the page then runs a new search
        logger.warning("cv change not kept: %s", type(error).__name__)


def _result(
    store: AnalysisStore[LlmExtraction], extraction: LlmExtraction, document_id: str
) -> CvResult:
    result = build_result(extraction, document_id, f"/api/v1/cv/{document_id}/details")
    result.kept = isinstance(store, PersistentStore) and store.durable
    return result


def _unknown() -> HTTPException:
    message = "CV inconnu ou supprimé : déposez-le à nouveau."
    return HTTPException(404, detail={"code": "unknown_cv", "message": message})


@router.get(
    "/{document_id}",
    response_model=CvResult,
    response_model_exclude_none=True,
    summary="Rouvrir un CV déjà analysé",
    description="Même résultat que l'extraction, sans nouvelle analyse (CV enregistré).",
    responses={404: {"description": "CV inconnu ou supprimé"}},
)
async def cv_result(request: Request, response: Response, document_id: str) -> CvResult:
    store: AnalysisStore[LlmExtraction] = request.app.state.analyses
    stored = await run_in_threadpool(store.get, document_id, owner(request))
    if stored is None:
        raise _unknown()
    response.headers["Cache-Control"] = "no-store"
    return _result(store, stored.value, document_id)


@router.delete(
    "/{document_id}",
    status_code=204,
    summary="Supprimer le CV",
    description="Efface l'analyse du CV de la base locale et de la mémoire.",
    responses={404: {"description": "CV inconnu ou déjà supprimé"}},
)
async def delete_cv(request: Request, document_id: str) -> Response:
    store: AnalysisStore[LlmExtraction] = request.app.state.analyses
    user = owner(request)
    if not await run_in_threadpool(store.delete, document_id, user):
        raise _unknown()
    # the latest results quote what the agent read in this CV: they go with it
    await run_in_threadpool(request.app.state.auth.accounts.drop_item, user, "last_search", "last")
    await run_in_threadpool(request.app.state.auth.accounts.drop_item, user, "last_company", "last")
    return Response(status_code=204)


@router.get(
    "/{document_id}/details",
    response_model=CvDetails,
    summary="Détails de vérification d'un CV déjà analysé",
    description=(
        "Sans `ref` : chaque section avec ses lignes sources et la trace du modèle. "
        "Avec `ref` (ex. `experience.0`, `skills.3`, `candidate`, `section.2`) : la valeur "
        "complète, l'origine de chaque champ (llm vérifié ou règle), les lignes sources "
        "(texte, page, bbox, police) et les valeurs rejetées de sa section. "
        "CV enregistré dans la base locale jusqu'à son remplacement ou sa suppression "
        "(mémoire seulement, 30 min, sans DATABASE_URL)."
    ),
    responses={404: {"description": "Analyse inconnue ou expirée, ou ref inexistante"}},
)
async def cv_details(
    request: Request,
    response: Response,
    document_id: str,
    ref: Annotated[
        str | None, Query(description="Élément à vérifier, copié depuis le résultat")
    ] = None,
) -> CvDetails:
    store: AnalysisStore[LlmExtraction] = request.app.state.analyses
    stored = await run_in_threadpool(store.get, document_id, owner(request))
    if stored is None:
        raise HTTPException(
            404,
            detail={"code": "unknown_analysis", "message": "Analyse inconnue ou expirée."},
        )
    try:
        details = build_details(stored.value, stored.lines, document_id, ref)
    except UnknownRef:
        raise HTTPException(
            404, detail={"code": "unknown_ref", "message": f"Élément introuvable : {ref}"}
        ) from None
    response.headers["Cache-Control"] = "no-store"
    return details
