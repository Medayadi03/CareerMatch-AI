"""Job offer contracts: untrusted LLM drafts, then the verified offer profile.

Same division of labour as the CV: the model names things (title, company, skills); the
code decides what is mandatory or optional from the offer's own words (section heading,
'un plus', 'requis'...) and rejects anything absent from the source.
"""

from typing import Annotated, Literal

from pydantic import BaseModel, Field

from app.documents.ocr import OcrInfo
from app.extraction.models import Draft, JudgedTerm, Name, Short
from app.llm.types import CallRecord

OfferKind = Literal[
    "header",
    "company",
    "responsibilities",
    "deliverables",
    "requirements",
    "preferred",
    "stack",  # the project's technologies ('Environnement technique'); see extractor
    "benefits",
    "conditions",
    "other",
]
Strength = Literal["mandatory", "optional", "mentioned"]
Category = Literal["technical", "soft_skill", "language", "domain", "certification", "other"]


# ---------- LLM drafts (untrusted) ----------


class OfferHeaderDraft(Draft):
    title: Short | None
    company: Short | None
    location: Short | None
    contract_type: Short | None
    duration: Short | None
    work_mode: Short | None
    experience: Short | None
    education: Annotated[str, Field(max_length=150)] | None


class RequirementDraft(Draft):
    name: Name
    category: Category
    strength: Literal["mandatory", "optional", "unspecified"]


class RequirementsDraft(Draft):
    items: list[RequirementDraft] = Field(max_length=80)


# ---------- verified offer ----------


class Requirement(BaseModel):
    name: str = Field(description="As the offer writes it")
    normalized: str | None = Field(
        default=None, description="One name per skill: 'JS' -> 'JavaScript', 'English' -> 'anglais'"
    )
    aliases: list[str] = Field(
        default_factory=list, description="Other wordings of the same skill in the offer"
    )
    category: Category
    strength: Strength
    reason: str = Field(
        description="Why this strength: 'cue: un plus', 'section: Profil recherché', 'model'"
    )
    level: str | None = Field(default=None, description="Languages: 'B2', 'courant'...")
    unverified: bool = Field(
        default=False,
        description="Image offers: a tool-like name found in no lexicon (possible OCR misread): "
        "shown, not scored",
    )
    skill_score: float | None = Field(
        default=None, description="Skill judge probability, for names outside the taxonomy"
    )
    source: str = Field(description="The offer line that names it")
    group: str | None = Field(
        default=None,
        description="Alternatives written 'A, B ou C': one of the group is enough (ADR-058)",
    )
    evidence: list[str] = Field(min_length=1)


class OfferSection(BaseModel):
    kind: OfferKind
    heading: str | None
    evidence: list[str]


class OfferProfile(BaseModel):
    schema_version: Literal["1.0"] = "1.0"
    title: str | None = None
    company: str | None = None
    location: str | None = None
    contract_type: str | None = None
    duration: str | None = None
    work_mode: str | None = None
    experience: str | None = None
    experience_years_min: int | None = Field(default=None, description="Parsed by code")
    education: str | None = None
    requirements: list[Requirement] = Field(default_factory=list)
    responsibilities: list[str] = Field(default_factory=list)
    constraints: list[str] = Field(
        default_factory=list,
        description="Availability, licence, agreement, mobility, work permit, place: copied",
    )
    deliverables: list[str] = Field(
        default_factory=list, description="'Livrables' section or label, copied by code"
    )
    sections: list[OfferSection] = Field(default_factory=list)


class OfferRejection(BaseModel):
    field: str
    value: str
    reason: Literal[
        "not_in_source",
        "is_heading",
        "not_a_skill",
        "constraint",
        "qualification",
        "mission_verb",
        "deliverable",
        "generic",
        "fragment",
        "not_a_duration",
        "is_title",
        "not_the_title",
        "learned_not_skill",
    ]


class OfferCall(BaseModel):
    task: str
    section: str | None
    record: CallRecord
    rejections: list[OfferRejection] = Field(default_factory=list)


class OfferTotals(BaseModel):
    llm_calls: int
    cache_hits: int
    prompt_tokens: int
    completion_tokens: int
    rejected_values: int
    lexicon_additions: int
    wall_ms: float


class ReviewIssue(BaseModel):
    """One point raised by the review agent, the code's check, the extractor's answer."""

    kind: Literal["missing_skill", "not_a_skill", "missing_mission", "wrong_title"]
    value: str
    line_id: str | None = None
    line: str | None = Field(default=None, description="The cited source line")
    check: Literal["confirmed", "uncertain", "refuted"]
    evidence: str = Field(description="What the code checked (source, taxonomy, spaCy)")
    answer: str | None = Field(default=None, description="Extractor's answer when discussed")
    applied: bool


class OfferReview(BaseModel):
    issues: list[ReviewIssue] = Field(default_factory=list)
    discussed: bool = Field(default=False, description="The extractor was asked to answer")


class OfferExtraction(BaseModel):
    method: Literal["offer-sectioned-v1"] = "offer-sectioned-v1"
    model: str
    prompt_version: str
    status: Literal["completed", "degraded", "unavailable"]
    source_type: Literal["texte", "pdf", "image"] = Field(
        default="texte", description="How the offer was given: pasted text, PDF or image"
    )
    ocr: OcrInfo | None = Field(default=None, description="Image only: how the OCR went")
    judged_out: list[JudgedTerm] = Field(
        default_factory=list, description="Requirements the skill judge read as noise"
    )
    profile: OfferProfile
    nlp_model: str | None = Field(
        default=None,
        description="spaCy model that read the grammar (verbs, names); None = rules only",
    )
    extraction_version: str | None = Field(
        default=None, description="Kept extractions with another version are made again"
    )
    joined_lines: dict[str, list[str]] = Field(
        default_factory=dict,
        description="Lines cut by the layout or a page break, joined: kept id -> source ids",
    )
    furniture_lines: list[str] = Field(
        default_factory=list, description="Running headers, footers, page numbers set aside"
    )
    review: OfferReview | None = Field(
        default=None, description="Review agent, code checks and discussion (ADR-055)"
    )
    section_roles: dict[str, str] = Field(
        default_factory=dict,
        description="Headings outside the vocabulary and the role the local agent gave them",
    )
    calls: list[OfferCall]
    totals: OfferTotals
