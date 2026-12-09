"""Contracts of the internship search agent (API and graph state)."""

from typing import Literal

from pydantic import BaseModel, Field

from app.matching.models import Verdict

SourceName = Literal["pfebooks"]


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


class SearchHit(BaseModel):
    rank: int
    offer: SourceOffer
    prefilter: float
    query_terms: list[str]
    cv_skills: list[str]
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


class SearchResponse(BaseModel):
    mode: Literal["query", "profile"] = "query"
    query: str
    location: str
    expanded: list[str] = Field(description="Query wordings used for the quick ranking")
    found: int
    analysed: int
    hits: list[SearchHit]
    linkedin: LinkedInLink
    steps: list[AgentStep]
    limits: list[str]
