"""LaTeX CV improvement (docs/CV_LATEX.md): proposals, then the file with the accepted ones.

The .tex is read in memory for the request only, never stored nor logged. The comparison it
builds on is the « CV × Offre » analysis of the same account (`match_id`).
"""

from typing import Annotated

from fastapi import APIRouter, File, Form, HTTPException, Request, Response, UploadFile
from starlette.concurrency import run_in_threadpool

from app.api.match import MatchAnalysis
from app.auth.deps import owner
from app.cvtex.agent import apply, review_tex
from app.cvtex.models import ApplyRequest, ApplyResult, TexReview
from app.extraction.store import AnalysisStore
from app.llm.routing import CascadeRouter

router = APIRouter(prefix="/api/v1/cvtex", tags=["cv-latex"])
MAX_BYTES = 300_000


def _error(status: int, code: str, message: str) -> HTTPException:
    return HTTPException(status_code=status, detail={"code": code, "message": message})


def _decode(data: bytes) -> str:
    if not data.strip():
        raise _error(422, "empty_tex", "Fichier .tex vide.")
    if len(data) > MAX_BYTES:
        raise _error(413, "tex_too_large", "Fichier .tex trop volumineux (300 Ko au plus).")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise _error(
            422, "not_utf8", "Enregistrez le fichier en UTF-8 (Overleaf le fait par défaut)."
        ) from None


@router.post(
    "/proposals",
    response_model=TexReview,
    summary="Propositions d'amélioration d'un CV LaTeX pour une offre (à accepter une à une)",
    description=(
        "Envoyez le fichier .tex principal du CV et le `match_id` de la comparaison CV × "
        "offre. Seul le texte change, jamais la mise en page ; aucune technologie absente du "
        "CV n'est ajoutée ; chaque proposition a passé les contrôles du code."
    ),
)
async def proposals(
    request: Request,
    response: Response,
    file: Annotated[UploadFile, File(description="Fichier .tex principal du CV")],
    match_id: Annotated[str, Form(max_length=64)],
) -> TexReview:
    if not (file.filename or "").lower().endswith(".tex"):
        raise _error(422, "not_tex", "Choisissez le fichier .tex de votre CV.")
    source = _decode(await file.read(MAX_BYTES + 1))
    store: AnalysisStore[MatchAnalysis] = request.app.state.matches
    stored = store.get(match_id, owner(request))
    if stored is None:
        raise _error(404, "unknown_match", "Comparaison expirée : relancez l'analyse de l'offre.")
    llm: CascadeRouter = request.app.state.llm
    analysis = stored.value
    try:
        review = await run_in_threadpool(review_tex, source, analysis.report, analysis.offer, llm)
    except ValueError as error:
        raise _error(422, "unsupported_tex", str(error)) from None
    response.headers["Cache-Control"] = "no-store"
    return review


@router.post(
    "/apply",
    response_model=ApplyResult,
    summary="Le .tex avec les propositions acceptées (revérifiées une à une)",
)
async def apply_route(request: Request, response: Response, body: ApplyRequest) -> ApplyResult:
    try:
        result = await run_in_threadpool(apply, body.tex, body.accepted)
    except ValueError as error:
        raise _error(422, "unsupported_tex", str(error)) from None
    response.headers["Cache-Control"] = "no-store"
    return result
