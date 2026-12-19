"""Subject documents of an account: built once from the PDF, kept until deleted.

Stored under the account (user_items, kind `subject_document`, 10 documents at most: the
oldest goes). The extraction of a subject is made once (local model, ~25 s) and kept with
it: every later view, CV version or « Analyse complète » reuses it without the model.
"""

import hashlib
import time
import uuid
from collections.abc import Callable
from threading import Lock

from app.auth.repository import AccountRepository
from app.documents.reading import READER_VERSION
from app.extraction.models import CandidateProfile
from app.offers.models import OfferExtraction
from app.offers.nlp import shared as offer_nlp
from app.offers.version import extraction_version
from app.search.agent import verdict_of
from app.search.models import SourceOffer
from app.subjects.models import (
    DocumentSummary,
    ScanReading,
    StoredDocument,
    StoredSubject,
    Subject,
    SubjectDocument,
)
from app.subjects.ranking import domains, known_terms, quick_scores, technologies
from app.subjects.reader import Reading
from app.subjects.structure_agent import PROMPT_VERSION as STRUCTURE_VERSION

KIND = "subject_document"
# Raise when the reader's rules change how a PDF is cut into subjects.
READING_VERSION = "subject-reading-2026-12-18-template"
MAX_DOCUMENTS = 10
LIMITS = [
    "Titres, domaines et sujets repérés par des règles de mise en page (libellés « Sujet 3 : », "
    "pages, rubriques répétées, taille et gras), parfois aidées du modèle local qui désigne "
    "des lignes sans rien écrire : vérifiez le découpage sur le PDF (pages indiquées).",
    "Présentations et extraits recopiés du PDF, sans reformulation.",
    "Le pourcentage reprend l'analyse « CV × Offre » : adéquation aux exigences écrites, pas "
    "une probabilité d'être retenu.",
    "Domaines déduits des technologies et domaines connus de la taxonomie nommés dans le texte.",
]
_lock = Lock()  # read-modify-write of one stored document (extractions arrive one by one)


def subject_url(document_id: str, index: int) -> str:
    """Stable key of a subject (applications, search list); not a web page."""
    return f"document://{document_id}/{index}"


def source_offer(document: StoredDocument, subject: Subject) -> SourceOffer:
    return SourceOffer(
        source="document",
        url=subject_url(document.id, subject.index),
        title=subject.title,
        company=document.name,
        text=subject.text,
    )


def build(
    reading: Reading,
    name: str,
    pages: int,
    cv: CandidateProfile,
    ocr: ScanReading | None = None,
    print_: str | None = None,
) -> StoredDocument:
    subjects: list[StoredSubject] = []
    for index, found in enumerate(reading.subjects):
        names = known_terms(f"{found.title}\n{found.text}")
        subjects.append(
            StoredSubject(
                index=index,
                title=found.title,
                page=found.page,
                last_page=found.last_page,
                section=found.section,
                summary=found.summary,
                mentions=found.mentions,
                text=found.text,
                domains=domains(names),
                technologies=technologies(names),
            )
        )
    document = StoredDocument(
        id=uuid.uuid4().hex,
        name=name,
        kind=reading.kind,
        pages=pages,
        created=int(time.time() * 1000),
        outline=reading.outline,
        subjects=subjects,
        ocr=ocr,
        method=reading.method,
        warnings=reading.warnings,
        fingerprint=print_,
    )
    return rescore(document, cv)


def rescore(document: StoredDocument, cv: CandidateProfile) -> StoredDocument:
    """Quick ranking and percentages for this CV (deterministic: no model call)."""
    offers = [source_offer(document, subject) for subject in document.subjects]
    quick = quick_scores(offers, cv) if offers else {}
    subjects = []
    for subject in document.subjects:
        score, skills = quick.get(subject_url(document.id, subject.index), (0.0, []))
        analysis = verdict_of(subject.extraction, cv) if subject.extraction else None
        subjects.append(
            subject.model_copy(
                update={"prefilter": score, "cv_skills": skills, "analysis": analysis}
            )
        )
    return document.model_copy(update={"subjects": subjects})


def view(document: StoredDocument) -> SubjectDocument:
    return SubjectDocument(
        id=document.id,
        name=document.name,
        kind=document.kind,
        pages=document.pages,
        created=document.created,
        outline=document.outline,
        subjects=[
            Subject.model_validate(s.model_dump(exclude={"extraction"})) for s in document.subjects
        ],
        ocr=document.ocr,
        method=document.method,
        warnings=document.warnings,
        limits=LIMITS,
    )


def summary(document: StoredDocument) -> DocumentSummary:
    scores = [
        s.analysis.score
        for s in document.subjects
        if s.analysis is not None and s.analysis.assessable and s.analysis.score is not None
    ]
    return DocumentSummary(
        id=document.id,
        name=document.name,
        kind=document.kind,
        pages=document.pages,
        subjects=len(document.subjects),
        analysed=sum(1 for s in document.subjects if s.extraction is not None),
        best=max(scores, default=None),
        created=document.created,
    )


def fingerprint(content: bytes, settings: str) -> str:
    """The PDF's bytes and what changes its reading (reader rules, structure agent, OCR)."""
    digest = hashlib.sha256(content)
    digest.update(f"|{READING_VERSION}|{READER_VERSION}|{STRUCTURE_VERSION}|{settings}".encode())
    return digest.hexdigest()


def stale(extraction: OfferExtraction) -> bool:
    """Made by an older extraction (prompts, rules, role agent, spaCy): made again once, so
    a document read before gives the same result as a new one (ADR-053)."""
    expected = extraction_version(extraction.model, offer_nlp().model)
    return extraction.extraction_version != expected


def _fresh(document: StoredDocument) -> StoredDocument:
    if not any(s.extraction is not None and stale(s.extraction) for s in document.subjects):
        return document
    subjects = [
        s.model_copy(update={"extraction": None, "analysis": None})
        if s.extraction is not None and stale(s.extraction)
        else s
        for s in document.subjects
    ]
    return document.model_copy(update={"subjects": subjects})


def documents(accounts: AccountRepository, user: str) -> list[StoredDocument]:
    kept: list[StoredDocument] = []
    for item in accounts.items(user, KIND):  # most recent first
        try:
            kept.append(_fresh(StoredDocument.model_validate(item)))
        except ValueError:
            continue  # a row from an older contract is skipped, never a 500
    return kept


def already_read(
    accounts: AccountRepository, user: str, print_: str, cv: CandidateProfile
) -> StoredDocument | None:
    """The same PDF read before by this account: given back with its kept analyses, ranked
    for this CV (no model call), and moved to the top of the list."""
    found = next((d for d in documents(accounts, user) if d.fingerprint == print_), None)
    if found is None:
        return None
    document = rescore(found, cv)
    with _lock:
        accounts.drop_item(user, KIND, document.id)
        save(accounts, user, document)
    return document


def load(accounts: AccountRepository, user: str, document_id: str) -> StoredDocument | None:
    return next((d for d in documents(accounts, user) if d.id == document_id), None)


def save(accounts: AccountRepository, user: str, document: StoredDocument) -> None:
    accounts.put_item(user, KIND, document.id, document.model_dump(mode="json"))


def keep_new(accounts: AccountRepository, user: str, document: StoredDocument) -> None:
    """Save a new document; beyond 10, the oldest is forgotten."""
    with _lock:
        save(accounts, user, document)
        for oldest in documents(accounts, user)[MAX_DOCUMENTS:]:
            accounts.drop_item(user, KIND, oldest.id)


def extraction_of(
    accounts: AccountRepository,
    user: str,
    document_id: str,
    index: int,
    extract: Callable[[str], OfferExtraction],
    cv: CandidateProfile | None = None,
) -> tuple[StoredDocument, StoredSubject] | None:
    """The subject's extraction, made now if it is the first time, then kept with it (and
    the percentages for `cv`, so the list of documents shows the best one)."""
    document = load(accounts, user, document_id)
    subject = document.subjects[index] if document and 0 <= index < len(document.subjects) else None
    if document is None or subject is None:
        return None
    if subject.extraction is not None:  # kept and current (stale ones are dropped on load)
        return document, subject
    extraction = extract(subject.text)  # the slow step, outside the lock
    extraction.source_type = "pdf"
    if extraction.status == "unavailable":
        return document, subject.model_copy(update={"extraction": extraction})  # not kept
    with _lock:
        current = load(accounts, user, document_id)
        if current is None:
            return None  # deleted meanwhile
        subjects = list(current.subjects)
        subjects[index] = subjects[index].model_copy(update={"extraction": extraction})
        current = current.model_copy(update={"subjects": subjects})
        if cv is not None:
            current = rescore(current, cv)
        save(accounts, user, current)
    return current, current.subjects[index]
