"""Matching contracts. Everything here is computed by code, except ``RecruiterReview``."""

from typing import Annotated, Literal

from pydantic import BaseModel, Field

from app.extraction.models import Draft
from app.llm.types import CallRecord

Status = Literal[
    "used", "listed", "certified", "learning", "via_domain", "transferable", "adaptable", "missing"
]
Verdict = Literal["fort", "bon", "partiel", "faible", "non_evaluable"]


class CvEvidence(BaseModel):
    ref: str = Field(description="Item of the CV result: 'experience.0', 'skills.3'")
    label: str = Field(description="« Title » @ Organization (dates)")


class RequirementMatch(BaseModel):
    name: str
    canonical: str
    strength: Literal["mandatory", "optional", "mentioned"]
    domain: str | None
    status: Status
    kind: Literal["technology", "domain", "unknown"] = Field(
        default="technology",
        description="technology and domain are scored; unknown is shown, never scored",
    )
    weight: float = Field(
        default=0, description="Weight in the score: strength x 1.5 in the offer's main domain"
    )
    proximity: Literal["same", "near"] | None = Field(
        default=None, description="adaptable: the practised field is the same or a close one"
    )
    coverage: float = Field(ge=0, le=1)
    via: list[str] = Field(
        default_factory=list, description="Substitute or field skills that justify a partial match"
    )
    evidence: list[CvEvidence] = Field(default_factory=list)
    offer_source: str
    alternatives: list[str] = Field(
        default_factory=list,
        description="Other options of 'A, B ou C': one of them is enough, counted once",
    )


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


class AdaptationTip(BaseModel):
    """A tool the CV does not prove, and how to close the gap (deterministic plan)."""

    skill: str
    strength: Literal["mandatory", "optional", "mentioned"]
    status: str = Field(description="adaptable, transferable or missing")
    domain: str | None
    base: list[str] = Field(default_factory=list, description="Practised tools it builds on")
    base_project: str | None = Field(default=None, description="Where the base was practised")
    actions: list[str]


class Adaptation(BaseModel):
    """How well the candidate can adapt to what the CV does not prove.

    score = sum(weight x a) / sum(weight) over the unproven technologies, a = 1 for a
    same-family tool or the same field practised, 0.5 for a close field, 0 otherwise.
    None when nothing is missing. Not a hiring probability."""

    score: int | None = Field(default=None, ge=0, le=100)
    gaps: int = 0
    adaptable: int = 0
    tips: list[AdaptationTip] = Field(default_factory=list)


class MatchReport(BaseModel):
    taxonomy_version: str
    score: int = Field(ge=0, le=100, description="Not a hiring probability")
    assessable: bool = Field(
        default=True,
        description="False when the offer names no technology and no field: no score shown",
    )
    main_domain: str | None = Field(
        default=None, description="Domain the offer weighs most: its requirements count x1.5"
    )
    generic_terms: list[str] = Field(
        default_factory=list, description="'Engineering', 'Software': listed, never scored"
    )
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
    adaptation: Adaptation = Field(default_factory=Adaptation)
    bonus_points: int = Field(
        default=0, ge=0, le=5, description="Unscored terms the CV shows anyway: +5 at most"
    )
    bonus_terms: list[str] = Field(default_factory=list)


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
