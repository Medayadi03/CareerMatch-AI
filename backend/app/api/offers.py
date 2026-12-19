"""Job offer analysis.

POST /api/v1/offers/extract              -> what the employer asks for (clean lists)
GET  /api/v1/offers/{id}/details?ref=... -> why each requirement is mandatory/optional
"""

from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query, Request, Response
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile as StarletteUploadFile

from app.api.documents import parse_upload
from app.auth.deps import owner
from app.core.config import Settings
from app.documents.layout import LayoutLine, inspect_layout
from app.documents.ocr import OcrError, OcrInfo, fix_ocr_text, image_format, ocr_isolated
from app.documents.vision import VisionReader
from app.extraction.store import AnalysisStore
from app.llm.routing import CascadeRouter
from app.matching.judging import judge_offer
from app.matching.skill_judge import SkillJudge
from app.offers.crossread import cross_check, read_with_vision, witness_only
from app.offers.extractor import extract_offer
from app.offers.models import OfferExtraction
from app.offers.sections import text_lines
from app.offers.verification import closest_technology, technology_lexicon, verify_requirements
from app.offers.view import (
    OfferDetails,
    OfferResult,
    UnknownRequirement,
    build_offer_details,
    build_offer_result,
)

router = APIRouter(prefix="/api/v1/offers", tags=["offers"])


def _error(status: int, code: str, message: str) -> HTTPException:
    return HTTPException(status, detail={"code": code, "message": message})


SourceType = Literal["texte", "pdf", "image"]
SOURCE_TYPES: tuple[SourceType, ...] = ("texte", "pdf", "image")

# The form is documented here and parsed by hand: Swagger sends an empty string for an
# unselected file field, which a typed `UploadFile` parameter rejects with 422 (observed
# with type 'texte'). Reading the form directly lets the route ignore the unused field.
FORM_SCHEMA = {
    "requestBody": {
        "required": True,
        "content": {
            "multipart/form-data": {
                "schema": {
                    "type": "object",
                    "required": ["source_type"],
                    "properties": {
                        "source_type": {
                            "type": "string",
                            "enum": list(SOURCE_TYPES),
                            "default": "texte",
                            "description": "texte : remplir `text` ; pdf ou image : choisir `file`",
                        },
                        "text": {
                            "type": "string",
                            "description": "Type texte : l'offre copiée-collée",
                        },
                        "file": {
                            "type": "string",
                            "format": "binary",
                            "description": (
                                "Type pdf : l'offre en PDF ; type image : capture PNG, "
                                "JPEG ou WebP (10 Mio maximum)"
                            ),
                        },
                    },
                }
            }
        },
    }
}


@router.post(
    "/extract",
    response_model=OfferResult,
    response_model_exclude_none=True,
    summary="Analyser une offre (texte, PDF ou image) : exigences obligatoires et facultatives",
    description=(
        "Choisir `source_type` : **texte** (coller l'offre dans `text`), **pdf** ou **image** "
        "(choisir le fichier dans `file` ; une image, par exemple une capture LinkedIn, est "
        "lue par OCR Tesseract local, sans token). Le traitement est ensuite le même : "
        "chaque compétence est classée obligatoire, facultative ou simplement citée dans les "
        "missions, d'après les "
        "mots de l'offre (« un plus », « requis », rubrique « Profil recherché »...). Toutes "
        "les valeurs sont vérifiées dans le texte source."
    ),
    responses={
        413: {"description": "Texte ou fichier trop long"},
        415: {"description": "Type de fichier incorrect"},
        422: {"description": "Type inconnu, champ manquant ou contraire au type, offre vide"},
        503: {"description": "OCR indisponible (Tesseract absent)"},
        504: {"description": "Délai de lecture de l'image dépassé"},
    },
    openapi_extra=FORM_SCHEMA,
)
async def extract_offer_route(request: Request, response: Response) -> OfferResult:
    settings: Settings = request.app.state.settings
    form = await request.form(max_files=1, max_fields=3)
    source_type = str(form.get("source_type") or "texte").strip().lower()
    raw_text, raw_file = form.get("text"), form.get("file")
    text = raw_text.strip() if isinstance(raw_text, str) else ""
    # An unselected file arrives as '' (Swagger) or not at all: both mean 'no file'.
    file = raw_file if isinstance(raw_file, StarletteUploadFile) and raw_file.filename else None
    if source_type not in SOURCE_TYPES:
        raise _error(
            422, "unknown_source_type", "source_type doit valoir « texte », « pdf » ou « image »."
        )
    lines: list[LayoutLine]
    ocr: OcrInfo | None = None
    witness: str | None = None  # Tesseract's text, when the VLM text is the primary one
    if source_type == "image":
        if file is None:
            raise _error(422, "missing_file", "Type image : choisissez la capture de l'offre.")
        if text:
            await file.close()
            raise _error(422, "type_mismatch", "Type image : laissez le champ texte vide.")
        try:
            content = await file.read(settings.pdf_max_bytes + 1)
        finally:
            await file.close()
        if len(content) > settings.pdf_max_bytes:
            raise _error(413, "file_too_large", "L'image dépasse la taille autorisée.")
        if image_format(content) is None:
            raise _error(415, "unsupported_image", "Image PNG, JPEG ou WebP requise.")
        try:
            read = await run_in_threadpool(
                ocr_isolated, content, settings.ocr_languages, settings.ocr_timeout_seconds
            )
        except OcrError as error:
            raise _error(error.status, error.code, str(error)) from None
        # Tesseract has validated the image (format, size); now the VLM reads it too.
        vision: VisionReader | None = request.app.state.vision
        seen, info = await run_in_threadpool(read_with_vision, vision, content, read.info)
        primary = seen if seen is not None else read.text
        if len(primary.strip()) < 50:
            raise _error(422, "no_text", "Presque aucun texte lisible dans cette image.")
        if len(primary) > settings.offer_max_characters:
            raise _error(413, "text_too_long", "Le texte lu dans l'image est trop long.")
        fixed, corrections = fix_ocr_text(primary, technology_lexicon(), closest_technology)
        if seen is not None:
            witness = fix_ocr_text(read.text, technology_lexicon(), closest_technology)[0]
            info = info.model_copy(update={"witness_only": witness_only(fixed, witness)})
        ocr = info.model_copy(update={"corrections": corrections})
        lines = text_lines(fixed)
    elif source_type == "pdf":
        if file is None:
            raise _error(422, "missing_file", "Type pdf : choisissez le fichier de l'offre.")
        if text:
            raise _error(422, "type_mismatch", "Type pdf : laissez le champ texte vide.")
        parsed = await parse_upload(request, file, "rules")
        if parsed.extraction_status == "blocked":
            raise _error(422, "no_text", "Aucun texte exploitable dans ce PDF.")
        lines = [line for page in inspect_layout(parsed.document).pages for line in page.lines]
    else:
        if file is not None:
            await file.close()
            raise _error(422, "type_mismatch", "Type texte : ne joignez pas de fichier.")
        if not text:
            raise _error(422, "missing_text", "Type texte : collez le texte de l'offre.")
        if len(text) > settings.offer_max_characters:
            raise _error(413, "text_too_long", "Le texte de l'offre est trop long.")
        lines = text_lines(text)
    llm: CascadeRouter = request.app.state.llm
    extraction = await run_in_threadpool(
        extract_offer,
        lines,
        llm,
        max_parallel=settings.llm_max_parallel,
        roles=settings.offer_role_agent,
        review=settings.offer_review_agent,
    )
    extraction.source_type = source_type  # type: ignore[assignment]
    if ocr is not None:
        # The model may still return a misread name: check every extracted technology.
        renamed, unverified = verify_requirements(extraction.profile)
        corrections = list(dict.fromkeys([*ocr.corrections, *renamed]))
        unconfirmed: list[str] = []
        if witness is not None:
            # VLM text, Tesseract as witness: a name the VLM alone read is not scored.
            unconfirmed, confirmed = cross_check(extraction.profile, witness)
            unverified = [name for name in unverified if name not in confirmed]
        ocr = ocr.model_copy(
            update={
                "corrections": corrections,
                "unverified": unverified,
                "unconfirmed": unconfirmed,
            }
        )
    extraction.ocr = ocr
    judge: SkillJudge | None = request.app.state.skill_judge
    if judge is not None:
        # Rerank and filter the names outside the taxonomy (text, PDF or image alike).
        removed = await run_in_threadpool(judge_offer, extraction.profile, judge)
        extraction.judged_out = removed or []
    store: AnalysisStore[OfferExtraction] = request.app.state.offers
    offer_id = store.put(extraction, {line.id: line for line in lines}, owner(request))
    response.headers["Cache-Control"] = "no-store"
    return build_offer_result(extraction, offer_id, f"/api/v1/offers/{offer_id}/details")


@router.get(
    "/{offer_id}/details",
    response_model=OfferDetails,
    summary="Détails de vérification d'une offre déjà analysée",
    description=(
        "Sans `ref` : toutes les exigences avec leur ligne source et leur raison, les "
        "sections et les appels au modèle (avec valeurs rejetées). Avec `ref` = le nom "
        "d'une compétence (ex. `Docker`) : cette exigence seulement."
    ),
    responses={404: {"description": "Offre inconnue ou expirée, ou compétence absente"}},
)
async def offer_details(
    request: Request,
    response: Response,
    offer_id: str,
    ref: Annotated[str | None, Query(description="Nom d'une compétence du résultat")] = None,
) -> OfferDetails:
    store: AnalysisStore[OfferExtraction] = request.app.state.offers
    stored = store.get(offer_id, owner(request))
    if stored is None:
        raise _error(404, "unknown_offer", "Offre inconnue ou expirée.")
    try:
        details = build_offer_details(stored.value, stored.lines, offer_id, ref)
    except UnknownRequirement:
        raise _error(404, "unknown_ref", f"Exigence introuvable : {ref}") from None
    response.headers["Cache-Control"] = "no-store"
    return details
