from typing import Annotated, Literal

from fastapi import APIRouter, File, HTTPException, Query, Request, Response, UploadFile
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile as StarletteUploadFile

from app.core.config import Settings
from app.documents.models import ParsingLimits
from app.documents.pipeline import ResumeAnalysis
from app.documents.service import DocumentServiceError, analyze_isolated
from app.extraction.extractor import extract_with_llm
from app.llm.routing import CascadeRouter

router = APIRouter(prefix="/api/v1/documents", tags=["documents"])


async def read_pdf(file: StarletteUploadFile, max_bytes: int) -> bytes:
    """The uploaded PDF, bounded (the type is checked again from its signature when parsed)."""
    try:
        if file.content_type not in {"application/pdf", "application/octet-stream"}:
            raise HTTPException(
                415,
                detail={"code": "unsupported_media_type", "message": "Un fichier PDF est requis."},
            )
        content = await file.read(max_bytes + 1)
    finally:
        await file.close()
    if len(content) > max_bytes:
        raise HTTPException(
            413,
            detail={"code": "file_too_large", "message": "Le fichier dépasse la taille autorisée."},
        )
    return content


async def parse_content(
    content: bytes, limits: ParsingLimits, timeout: float, mode: Literal["rules", "hybrid"]
) -> ResumeAnalysis:
    """Parsing in the isolated worker."""
    try:
        return await run_in_threadpool(analyze_isolated, content, limits, timeout, mode)
    except DocumentServiceError as error:
        raise HTTPException(
            error.status, detail={"code": error.code, "message": str(error)}
        ) from None


async def parse_upload(
    request: Request, file: StarletteUploadFile, mode: Literal["rules", "hybrid"]
) -> ResumeAnalysis:
    """Bounded upload, then parsing in the isolated worker (CV and offer PDF routes)."""
    settings: Settings = request.app.state.settings
    content = await read_pdf(file, settings.pdf_max_bytes)
    limits = ParsingLimits(
        max_bytes=settings.pdf_max_bytes,
        max_pages=settings.pdf_max_pages,
        max_characters=settings.pdf_max_characters,
    )
    timeout = settings.hybrid_timeout_seconds if mode == "hybrid" else settings.pdf_timeout_seconds
    return await parse_content(content, limits, timeout, mode)


@router.post(
    "/analyze",
    response_model=ResumeAnalysis,
    summary="Envoyer un CV PDF et inspecter le texte extrait",
    description=(
        "Texte par page, liens PDF, qualité et profil structuré avec preuves. "
        "Pas d'OCR : les images ne sont pas transcrites. Usage local sans persistance."
    ),
    responses={
        413: {"description": "Taille, pages ou texte au-delà des limites"},
        415: {"description": "Type de fichier incorrect"},
        422: {"description": "PDF vide, invalide ou protégé"},
        429: {"description": "Trop d'analyses simultanées"},
        408: {"description": "Envoi trop lent"},
        504: {"description": "Délai de parsing dépassé"},
    },
)
async def analyze_pdf(
    request: Request,
    response: Response,
    file: Annotated[
        UploadFile, File(description="Un CV au format PDF (10 Mio maximum par défaut)")
    ],
    mode: Annotated[
        Literal["rules", "hybrid", "llm"],
        Query(
            description=(
                "rules : règles locales ; llm : extraction par section avec Ollama local, "
                "valeurs vérifiées dans la source (recommandé) ; hybrid : ancien mode v6."
            )
        ),
    ] = "rules",
) -> ResumeAnalysis:
    result = await parse_upload(request, file, "hybrid" if mode == "hybrid" else "rules")
    settings: Settings = request.app.state.settings
    if mode == "llm" and result.extraction_status != "blocked":
        # Untrusted PDF parsing stays in the isolated worker; model calls run here so the
        # process-wide gateway cache is shared between requests.
        llm: CascadeRouter = request.app.state.llm
        result.extraction = await run_in_threadpool(
            extract_with_llm,
            result.document,
            llm,
            max_parallel=settings.llm_max_parallel,
            prompt_style=settings.llm_prompt_style,
        )
    response.headers["Cache-Control"] = "no-store"
    return result
