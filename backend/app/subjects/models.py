"""Contracts of the subject-document pipeline (docs/SUBJECT_DOCUMENTS.md).

A document is untrusted data: its text is read, never followed. Titles, domains and the
quick ranking are deterministic; the percentage is the same matching as « CV × Offre »,
on an extraction made once per subject and kept with the document (never again).
"""

from typing import Literal

from pydantic import BaseModel, Field

from app.offers.models import OfferExtraction
from app.search.models import OfferVerdict

DocumentKind = Literal["catalogue", "sujet", "autre"]
HeadingRole = Literal["sujet", "rubrique", "titre"]


class Heading(BaseModel):
    """One title of the document's outline, as written in the PDF."""

    text: str = Field(max_length=300)
    page: int = Field(ge=1)
    level: int = Field(ge=1, le=4, description="1: largest title of the document")
    role: HeadingRole = Field(
        description="sujet: starts a subject; rubrique: a section of a subject (Missions, "
        "Profil...); titre: any other title (company presentation, contacts...)"
    )


class Subject(BaseModel):
    """One internship subject found in the document."""

    index: int = Field(ge=0)
    title: str = Field(max_length=300)
    page: int = Field(ge=1)
    text: str = Field(description="The subject's text, as read in the PDF (untrusted)")
    domains: list[str] = Field(
        default_factory=list, description="Fields of the taxonomy the text names, main first"
    )
    technologies: list[str] = Field(default_factory=list, description="Known tools named")
    prefilter: float = Field(
        default=0, description="Quick ranking against the CV (0 token): skills and fields named"
    )
    cv_skills: list[str] = Field(default_factory=list, description="CV skills the text names")
    analysis: OfferVerdict | None = Field(
        default=None, description="Same analysis as « CV × Offre »; None: not analysed yet"
    )


class StoredSubject(Subject):
    """Server-side only: the extraction made once, reused for every later CV version."""

    extraction: OfferExtraction | None = None


class DocumentSummary(BaseModel):
    id: str
    name: str = Field(max_length=200)
    kind: DocumentKind
    pages: int
    subjects: int
    analysed: int
    best: int | None = Field(default=None, description="Best percentage among analysed subjects")
    created: int = Field(description="Epoch milliseconds")


class SubjectDocument(BaseModel):
    """What the page shows: the outline, every subject and its percentage when analysed."""

    id: str
    name: str = Field(max_length=200)
    kind: DocumentKind
    pages: int
    created: int
    outline: list[Heading]
    subjects: list[Subject]
    warnings: list[str] = Field(default_factory=list)
    limits: list[str] = Field(default_factory=list)


class StoredDocument(BaseModel):
    """Kept under the account (user_items, kind 'subject_document') until deleted."""

    id: str
    name: str
    kind: DocumentKind
    pages: int
    created: int
    outline: list[Heading]
    subjects: list[StoredSubject]
    warnings: list[str] = Field(default_factory=list)


class SubjectToAnalyse(BaseModel):
    cv_id: str = Field(max_length=100)
