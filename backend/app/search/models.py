"""Contracts of the internship search agent (API and graph state)."""

from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints

from app.matching.models import Verdict
from app.offers.sheet import SubjectSheet
from app.search.profile import CvInterests

# "document": a subject read in a PDF the candidate gave (app/subjects), not a web source
SourceName = Literal["pfebooks", "keejob", "linkedin", "document"]
OfferUrl = Annotated[str, StringConstraints(max_length=600)]


class SourceOffer(BaseModel):
    """An offer as published by a source: untrusted data, never an instruction."""

    source: SourceName
    url: str = Field(description="Original offer page (always shown, the source keeps credit)")
    title: str
    company: str | None = None
    location: str | None = None
    category: str | None = None
    types: list[str] = Field(default_factory=list, description="'PFE', 'Hybride'...")
    published: str | None = None
    text: str = Field(description="Offer text rebuilt from the source HTML (headings, bullets)")
    logo: str | None = Field(
        default=None, description="Company logo (offer page JSON-LD), analysed offers only"
    )


class Prefiltered(BaseModel):
    offer: SourceOffer
    score: float = Field(description="Quick ranking: query terms + CV skills named in the text")
    query_terms: list[str] = Field(default_factory=list)
    cv_skills: list[str] = Field(default_factory=list)
    cv_fields: list[str] = Field(default_factory=list, description="CV fields the offer names")


class OfferVerdict(BaseModel):
    """The same analysis as the Offer page (extraction, judge, matching), summarised."""

    status: Literal["completed", "degraded", "unavailable", "error"]
    score: int | None = None
    verdict: Verdict | None = None
    assessable: bool = False
    mandatory: str | None = Field(default=None, description="'3/5' mandatory skills covered")
    strengths: list[str] = Field(default_factory=list, description="Requirements the CV proves")
    gaps: list[str] = Field(default_factory=list, description="Mandatory skills not found")
    error: str | None = None
    elapsed_ms: float = 0
    sheet: SubjectSheet | None = Field(
        default=None, description="Missions, technologies, profile: the classified offer"
    )


class SearchHit(BaseModel):
    rank: int
    offer: SourceOffer
    prefilter: float
    query_terms: list[str]
    cv_skills: list[str]
    cv_fields: list[str] = Field(default_factory=list)
    analysis: OfferVerdict | None = Field(
        default=None, description="None: listed only (beyond the analysed top N)"
    )


class LinkedInLink(BaseModel):
    url: str
    note: str


class AgentStep(BaseModel):
    node: str
    detail: str
    elapsed_ms: float


class SearchRequest(BaseModel):
    cv_id: str = Field(description="`document_id` returned by /cv/extract")
    query: str | None = Field(
        default=None,
        min_length=2,
        max_length=80,
        description="Technology or field; omitted: spontaneous search for the CV profile",
    )
    location: str = Field(default="Tunisie", min_length=2, max_length=60)
    analyse: int = Field(
        default=10,
        ge=1,
        le=30,
        description="Offers analysed in detail (candidate's choice; about 15 s each)",
    )
    exclude: list[OfferUrl] = Field(
        default_factory=list,
        max_length=500,
        description="Offers the candidate already applied to: never listed nor analysed again",
    )


class OfferToAnalyse(BaseModel):
    """One offer of a search, analysed later (it replaces an offer the candidate applied to)."""

    cv_id: str
    offer: SourceOffer


class AnalysedOffer(BaseModel):
    analysis: OfferVerdict
    logo: str | None = None


class ImportedOffer(BaseModel):
    """An offer the candidate sent from a page they were reading (LinkedIn one-click import).

    Read by the candidate's own browser on the page they opened, one offer per click: no
    automated access to LinkedIn. Untrusted text: it only goes through the verified
    extraction, like any offer.
    """

    cv_id: str
    text: str = Field(min_length=40, max_length=20_000)
    title: str | None = Field(default=None, max_length=200)
    company: str | None = Field(default=None, max_length=120)
    url: str | None = Field(default=None, max_length=500)


class SearchResponse(BaseModel):
    mode: Literal["query", "profile"] = "query"
    query: str
    location: str
    expanded: list[str] = Field(description="Query wordings used for the quick ranking")
    found: int
    analysed: int
    hits: list[SearchHit]
    linkedin: LinkedInLink
    interests: CvInterests | None = Field(
        default=None, description="What the agent read in the CV (spontaneous search)"
    )
    steps: list[AgentStep]
    limits: list[str]


class LastSearch(BaseModel):
    """The account's latest results (user's request 2026-12-12): shown again at once when the
    page is reloaded, while a new search looks for offers published since. Kept with the
    account like the CV, dropped with the CV or the account; replaced by the next search."""

    cv_id: str = Field(max_length=100)
    at: int = Field(ge=0, description="End of the search, epoch milliseconds")
    target: int = Field(ge=1, le=50, description="Offers the candidate chose to see")
    result: SearchResponse
