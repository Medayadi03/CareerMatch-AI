"""Matching contracts. Everything here is computed by code, except ``RecruiterReview``."""

from typing import Annotated, Literal

from pydantic import BaseModel, Field

from app.extraction.models import Draft
from app.llm.types import CallRecord

Status = Literal["used", "listed", "learning", "via_domain", "transferable", "missing"]
Verdict = Literal["fort", "bon", "partiel", "faible"]


class CvEvidence(BaseModel):
    ref: str = Field(description="Item of the CV result: 'experience.0', 'skills.3'")
    label: str = Field(description="« Title » @ Organization (dates)")


class RequirementMatch(BaseModel):
    name: str
    canonical: str
    strength: Literal["mandatory", "optional", "mentioned"]
    domain: str | None
    status: Status
    coverage: float = Field(ge=0, le=1)
    via: list[str] = Field(
        default_factory=list, description="Substitute or field skills that justify a partial match"
    )
    evidence: list[CvEvidence] = Field(default_factory=list)
    offer_source: str


class LanguageMatch(BaseModel):
    name: str
    strength: Literal["mandatory", "optional", "mentioned"]
    required_level: str | None
    cv_level: str | None
    status: Literal["met", "below", "level_unknown", "missing"]
    coverage: float


class DomainFit(BaseModel):
    domain: str
    offer_weight: float
    offer_skills: list[str]
    candidate: Literal["pratiqué", "déclaré", "absent"]
    candidate_skills: list[str]


class ExperienceFit(BaseModel):
    required_text: str | None
    required_years: int | None
    candidate_months: int = Field(description="Merged experience periods, approximate")
    status: Literal["met", "below", "not_required"]


class Coverage(BaseModel):
    covered: float
    total: int


class MatchReport(BaseModel):
    taxonomy_version: str
    score: int = Field(ge=0, le=100, description="Not a hiring probability")
    requirement_score: int = Field(ge=0, le=100, description="Weighted requirement coverage")
    domain_alignment: int = Field(
        ge=0, le=100, description="Share of the offer's domains practised (1) or declared (0.5)"
    )
    verdict: Verdict
    mandatory: Coverage
    optional: Coverage
    requirements: list[RequirementMatch]
    languages: list[LanguageMatch]
    domains: list[DomainFit]
    candidate_other_domains: list[str]
    experience: ExperienceFit
    education_required: str | None
    education_candidate: str | None
    soft_skills_to_check: list[str] = Field(
        default_factory=list, description="Not verifiable on a CV: to probe in interview"
    )


# ---------- senior-recruiter signals (deterministic, MATCHING_SPEC §3.3) ----------


class EntrySignal(BaseModel):
    """What a senior recruiter reads in one experience, project or association."""

    ref: str = Field(description="Item of the CV result: 'projects[0]'")
    section: str
    label: str
    requirements: list[str] = Field(
        default_factory=list, description="Offer skills the ATS found in this entry"
    )
    contribution: str | None = Field(
        default=None, description="Action verb showing personal contribution, as written"
    )
    depth: list[str] = Field(
        default_factory=list, description="Depth markers: déploiement, tests, CI/CD, évaluation"
    )
    metrics: list[str] = Field(default_factory=list, description="Figures tied to a result")
    team: str | None = None
    line_ids: list[str] = Field(default_factory=list)


class SeniorSignals(BaseModel):
    entries: list[EntrySignal]
    unused_skills: list[str] = Field(
        default_factory=list,
        description="Technical skills of the skills section never used in an entry",
    )
    wording: list[str] = Field(
        default_factory=list,
        description="Offer terms the CV writes differently ('K8s' for Kubernetes)",
    )
    links: list[str] = Field(default_factory=list, description="GitHub, portfolio, LinkedIn")
    disagreements: list[str] = Field(
        default_factory=list,
        description="Matcher and ATS disagree on a skill: shown, never silently resolved",
    )


# ---------- recruiter review (one LLM call over the facts) ----------

# No regex pattern: Ollama's grammar compiler rejects it (HTTP 400 'failed to parse
# grammar', observed). Unknown ids are rejected by the verification instead.
FactId = Annotated[str, Field(min_length=2, max_length=4)]


# Every string bound stays <= gateway.GRAMMAR_MAX_LENGTH (200): larger bounds are removed
# from the grammar, the model then writes longer than Pydantic accepts (observed:
# schema_validation_failed after a repair, 1441 tokens wasted).
Sentence = Annotated[str, Field(min_length=1, max_length=200)]


class PointDraft(Draft):
    text: Sentence
    facts: list[FactId] = Field(min_length=1)


class ReviewDraft(Draft):
    # List sizes are not enforced by the grammar (maxItems is stripped): no Pydantic bound
    # here (it failed valid reviews), the code keeps the first items instead.
    summary: list[Sentence] = Field(min_length=1)
    strengths: list[PointDraft]
    gaps: list[PointDraft]
    advice: list[PointDraft]
    interview_questions: list[PointDraft]


class Point(BaseModel):
    text: str
    facts: list[str]


class RejectedPoint(BaseModel):
    section: str
    text: str
    reason: Literal[
        "unknown_fact", "unsupported_mention", "contradicts_facts", "contradicts_eligibility"
    ]


class RecruiterReview(BaseModel):
    status: Literal["completed", "fallback", "skipped"]
    eligibility: str | None = Field(
        default=None, description="ATS eligibility status, copied by code (never by the model)"
    )
    summary: str
    strengths: list[Point] = Field(default_factory=list)
    gaps: list[Point] = Field(default_factory=list)
    advice: list[Point] = Field(default_factory=list)
    interview_questions: list[Point] = Field(default_factory=list)
    rejected: list[RejectedPoint] = Field(default_factory=list)
    record: CallRecord | None = None
    prompt_version: str
