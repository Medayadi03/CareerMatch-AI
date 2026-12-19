"""Subject documents: a PDF with one internship subject or a company's catalogue of subjects.

POST   /api/v1/subjects/documents                          read the PDF: outline, subjects,
                                                           domains, quick ranking (0 token)
GET    /api/v1/subjects/documents                          the account's documents
GET    /api/v1/subjects/documents/{id}?cv_id=...           one document, scored for this CV
POST   /api/v1/subjects/documents/{id}/subjects/{n}/analyse  percentage (model once, then kept)
POST   /api/v1/subjects/documents/{id}/subjects/{n}/offer    full « CV × Offre » analysis
DELETE /api/v1/subjects/documents/{id}

Pipeline and limits: docs/SUBJECT_DOCUMENTS.md (ADR-049). The PDF itself is never kept: only
the text of the subjects, the outline and the extractions, under the account, until deleted.
"""

from collections.abc import Callable
from pathlib import PurePath
from typing import Annotated

from fastapi import APIRouter, File, Form, HTTPException, Path, Query, Request, Response, UploadFile
from starlette.concurrency import run_in_threadpool

from app.api.documents import parse_content, read_pdf
from app.auth.deps import owner
from app.auth.repository import AccountRepository
from app.core.config import Settings
from app.documents.layout import inspect_layout
from app.documents.models import ParsingLimits
from app.documents.ocr import OcrError
from app.documents.pdf_ocr import ocr_pdf_isolated
from app.extraction.models import CandidateProfile, LlmExtraction
from app.extraction.store import AnalysisStore
from app.offers.models import OfferExtraction
from app.offers.sections import text_lines
from app.offers.view import OfferResult, build_offer_result
from app.search.agent import prepare_offer, verdict_of
from app.subjects import service
from app.subjects.models import (
    DocumentSummary,
    ScanReading,
    Subject,
    SubjectDocument,
    SubjectToAnalyse,
)
from app.subjects.reader import read_subjects
from app.subjects.scanned import scanned_pages, with_ocr
from app.subjects.structure_agent import StructureAgent

router = APIRouter(prefix="/api/v1/subjects", tags=["subjects"])
Index = Annotated[int, Path(ge=0, le=200)]
DocumentId = Annotated[str, Path(min_length=1, max_length=64)]


def _error(status: int, code: str, message: str) -> HTTPException:
    return HTTPException(status, detail={"code": code, "message": message})


def _accounts(request: Request) -> AccountRepository:
    accounts: AccountRepository = request.app.state.auth.accounts
    return accounts


def _cv(request: Request, cv_id: str) -> CandidateProfile:
    cvs: AnalysisStore[LlmExtraction] = request.app.state.analyses
    cv = cvs.get(cv_id, owner(request))
    if cv is None:
        raise _error(404, "unknown_cv", "CV inconnu ou expiré : relancez l'analyse du CV.")
    return cv.value.profile


def _name(filename: str | None) -> str:
    stem = PurePath(filename or "").name.removesuffix(".pdf").removesuffix(".PDF").strip()
    return (stem or "Document")[:120]


def _unknown() -> HTTPException:
    return _error(404, "unknown_document", "Document ou sujet inconnu : redéposez le PDF.")


@router.post(
    "/documents",
    response_model=SubjectDocument,
    status_code=201,
    summary="Lire un PDF de sujets (un sujet ou un catalogue d'entreprise)",
    description=(
        "Extrait la structure du document (titres, domaines, extraits recopiés), repère chaque "
        "sujet de stage, ses domaines et ses technologies, puis classe les sujets par rapport "
        "au CV (règles déterministes ; le modèle local ne désigne des lignes que si les règles "
        "hésitent). Le pourcentage de chaque sujet est ensuite calculé par `/analyse`, une "
        "seule fois par sujet. Le PDF n'est pas conservé."
    ),
    responses={
        413: {"description": "Taille, pages ou texte au-delà des limites"},
        415: {"description": "Type de fichier incorrect"},
        422: {"description": "PDF vide, invalide, protégé ou sans texte"},
    },
)
async def read_document(
    request: Request,
    response: Response,
    file: Annotated[UploadFile, File(description="Le PDF (sujet ou catalogue, 10 Mio maximum)")],
    cv_id: Annotated[str, Form(max_length=100, description="`document_id` du CV analysé")],
) -> SubjectDocument:
    cv = _cv(request, cv_id)
    settings: Settings = request.app.state.settings
    name = _name(file.filename)
    content = await read_pdf(file, settings.subject_pdf_max_bytes)
    accounts, user = _accounts(request), owner(request)
    print_ = service.fingerprint(
        content,
        f"ocr={settings.subject_ocr},agent={settings.subject_structure_agent},"
        f"pages={settings.subject_pdf_max_pages},chars={settings.offer_max_characters}",
    )
    known = await run_in_threadpool(service.already_read, accounts, user, print_, cv)
    if known is not None:  # the same PDF: same reading and kept analyses, in milliseconds
        response.headers["Cache-Control"] = "no-store"
        return service.view(known).model_copy(update={"reused": True})
    limits = ParsingLimits(
        max_bytes=settings.subject_pdf_max_bytes,
        max_pages=settings.subject_pdf_max_pages,
        max_characters=settings.subject_pdf_max_characters,
    )
    parsed = await parse_content(content, limits, settings.subject_parse_timeout_seconds, "rules")
    layout = inspect_layout(parsed.document)
    scanned = scanned_pages(parsed.document)
    ocr: ScanReading | None = None
    if scanned and settings.subject_ocr:
        try:
            read = await run_in_threadpool(
                ocr_pdf_isolated, content, scanned, settings.ocr_languages
            )
        except OcrError as error:
            raise _error(error.status, error.code, str(error)) from None
        layout, corrections = await run_in_threadpool(with_ocr, layout, read)
        ocr = ScanReading(
            pages=read.pages,
            failed=read.failed,
            mean_confidence=read.mean_confidence,
            low_confidence_lines=read.low_confidence_lines,
            corrections=corrections[:30],
            elapsed_ms=read.wall_ms,
        )
    if not any(line.text.strip() for page in layout.pages for line in page.lines):
        raise _error(422, "no_text", "Aucun texte lisible dans ce PDF, même par OCR.")
    agent = StructureAgent(request.app.state.llm) if settings.subject_structure_agent else None
    reading = await run_in_threadpool(read_subjects, layout, settings.offer_max_characters, agent)
    document = await run_in_threadpool(
        service.build, reading, name, len(layout.pages), cv, ocr, print_
    )
    await run_in_threadpool(service.keep_new, accounts, user, document)
    response.headers["Cache-Control"] = "no-store"
    return service.view(document)


@router.get("/documents", response_model=list[DocumentSummary], summary="Mes documents de sujets")
async def list_documents(request: Request, response: Response) -> list[DocumentSummary]:
    response.headers["Cache-Control"] = "no-store"
    kept = await run_in_threadpool(service.documents, _accounts(request), owner(request))
    return [service.summary(document) for document in kept]


@router.get(
    "/documents/{document_id}",
    response_model=SubjectDocument,
    summary="Un document : plan, sujets et pourcentages pour ce CV",
    description="Pourcentages recalculés pour le CV donné à partir des extractions gardées.",
)
async def get_document(
    request: Request,
    response: Response,
    document_id: DocumentId,
    cv_id: Annotated[str, Query(max_length=100)],
) -> SubjectDocument:
    cv = _cv(request, cv_id)
    stored = await run_in_threadpool(service.load, _accounts(request), owner(request), document_id)
    if stored is None:
        raise _unknown()
    response.headers["Cache-Control"] = "no-store"
    return service.view(await run_in_threadpool(service.rescore, stored, cv))


def _extractor(request: Request) -> Callable[[str], OfferExtraction]:
    state, settings = request.app.state, request.app.state.settings

    def extract(text: str) -> OfferExtraction:
        return prepare_offer(
            text,
            state.llm,
            state.skill_judge,
            settings.llm_max_parallel,
            roles=settings.offer_role_agent,
            review=settings.offer_review_agent,
        )

    return extract


@router.post(
    "/documents/{document_id}/subjects/{index}/analyse",
    response_model=Subject,
    summary="Pourcentage de correspondance d'un sujet (modèle local la première fois)",
    description=(
        "Même analyse que « CV × Offre » : extraction vérifiée (environ 25 s, une seule fois, "
        "gardée avec le document), puis matching déterministe avec le CV."
    ),
)
async def analyse_subject(
    request: Request,
    response: Response,
    document_id: DocumentId,
    index: Index,
    body: SubjectToAnalyse,
) -> Subject:
    cv = _cv(request, body.cv_id)
    found = await run_in_threadpool(
        service.extraction_of,
        _accounts(request),
        owner(request),
        document_id,
        index,
        _extractor(request),
        cv,
    )
    if found is None:
        raise _unknown()
    _, subject = found
    if subject.analysis is None and subject.extraction is not None:  # not kept (unavailable)
        subject = subject.model_copy(update={"analysis": verdict_of(subject.extraction, cv)})
    response.headers["Cache-Control"] = "no-store"
    return Subject.model_validate(subject.model_dump(exclude={"extraction"}))


@router.post(
    "/documents/{document_id}/subjects/{index}/offer",
    response_model=OfferResult,
    response_model_exclude_none=True,
    summary="Ouvrir un sujet dans « CV × Offre » (sans nouvelle extraction)",
    description=(
        "Place l'extraction gardée du sujet dans les offres du compte : la page lance ensuite "
        "ATS, comparaison et matching sémantique comme pour une offre déposée."
    ),
)
async def open_subject(
    request: Request, response: Response, document_id: DocumentId, index: Index
) -> OfferResult:
    accounts, user = _accounts(request), owner(request)
    found = await run_in_threadpool(
        service.extraction_of, accounts, user, document_id, index, _extractor(request)
    )
    if found is None or found[1].extraction is None:
        raise _unknown()
    subject = found[1]
    extraction = subject.extraction
    assert extraction is not None
    if extraction.status == "unavailable":
        raise _error(503, "model_unavailable", "Modèle local indisponible : réessayez.")
    offers: AnalysisStore[OfferExtraction] = request.app.state.offers
    lines = {line.id: line for line in text_lines(subject.text)}
    offer_id = offers.put(extraction.model_copy(deep=True), lines, user)
    response.headers["Cache-Control"] = "no-store"
    return build_offer_result(extraction, offer_id, f"/api/v1/offers/{offer_id}/details")


@router.delete("/documents/{document_id}", status_code=204, summary="Supprimer un document")
async def delete_document(request: Request, document_id: DocumentId) -> Response:
    removed = await run_in_threadpool(
        _accounts(request).drop_item, owner(request), service.KIND, document_id
    )
    if not removed:
        raise _unknown()
    return Response(status_code=204)
