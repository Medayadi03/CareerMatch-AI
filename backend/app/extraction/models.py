"""Two families of contracts.

*Drafts* are what the LLM may return: small, flat, one schema per section kind, citing
section-local line labels (``L1``...). They are untrusted.
*Profile* types are what the application consumes after deterministic verification:
every value was found in the source lines, every item keeps its global line IDs.
"""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.documents.profile_models import Contact

SectionKind = Literal[
    "header",
    "summary",
    "contact",
    "education",
    "experience",
    "projects",
    "associations",
    "skills",
    "languages",
    "certifications",
    "awards",
    "interests",
    "publications",
    "references",
    "unknown",
]
Short = Annotated[str, Field(max_length=100)]
Name = Annotated[str, Field(min_length=1, max_length=60)]
ENTRY_KINDS: frozenset[str] = frozenset({"education", "experience", "projects", "associations"})
Assertion = Literal["claimed", "learning", "desired"]


class Draft(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ---------- LLM drafts (untrusted) ----------


class IdentityDraft(Draft):
    full_name: Short | None
    headline: Annotated[str, Field(max_length=200)] | None
    location: Short | None
    target_role: Short | None
    # Only the first words: code expands to the whole paragraph (no long generation).
    presentation_start: Short | None


class LineLabel(Draft):
    """One object per source line: sequence labeling suits small models better than
    filling one record per item (observed: records fragmented into one object per field)."""

    # Every key is required (nullable, no default): with optional keys the model copied
    # whole title lines into `title` and left the other fields empty.
    line: int
    type: Literal["subheading", "new_item", "detail"]
    title: Short | None
    organization: Short | None
    location: Short | None
    dates: Short | None
    technologies: list[Name] = Field(max_length=40)


class EntriesDraft(Draft):
    lines: list[LineLabel] = Field(max_length=120)


class SkillDraft(Draft):
    name: Name
    assertion: Assertion = "claimed"


class SkillsDraft(Draft):
    # Group titles inside the section ('Langages', 'MLOps'): categories, never skills.
    subheadings: list[Short] = Field(max_length=30)
    items: list[SkillDraft] = Field(max_length=150)


class LanguageDraft(Draft):
    name: Name
    level: Short | None = None


class LanguagesDraft(Draft):
    items: list[LanguageDraft] = Field(max_length=20)


class CertificationDraft(Draft):
    name: Annotated[str, Field(min_length=1, max_length=150)]
    issuer: Short | None = None
    date: Short | None = None


class CertificationsDraft(Draft):
    items: list[CertificationDraft] = Field(max_length=40)


class SectionKindDraft(Draft):
    kind: Literal[
        "summary",
        "education",
        "experience",
        "projects",
        "associations",
        "skills",
        "languages",
        "certifications",
        "awards",
        "interests",
        "publications",
        "references",
        "other",
    ]


# ---------- Verified profile ----------


class DateRange(BaseModel):
    raw: str
    start: str | None = Field(default=None, description="YYYY or YYYY-MM")
    end: str | None = Field(default=None, description="YYYY or YYYY-MM")
    is_current: bool = False


FieldOrigin = Literal["llm", "rule"]


class Entry(BaseModel):
    kind: Literal["education", "experience", "projects", "associations"]
    subsection: str | None = Field(default=None, description="e.g. 'Projets personnels'")
    title: str | None = None
    organization: str | None = None
    location: str | None = None
    dates: DateRange | None = None
    description: str | None = Field(
        default=None, description="Detail lines joined, copied from the source (never generated)"
    )
    highlights: list[str] = Field(default_factory=list)
    technologies: list[str] = Field(default_factory=list)
    evidence: list[str] = Field(min_length=1, description="Global layout line IDs")
    origins: dict[str, FieldOrigin] = Field(
        default_factory=dict, description="Which component produced each scalar field"
    )


class Skill(BaseModel):
    name: str
    category: str | None = None
    assertion: Assertion = "claimed"
    evidence: list[str] = Field(min_length=1)
    skill_score: float | None = Field(
        default=None, description="Skill judge probability, for names outside the taxonomy"
    )


class Language(BaseModel):
    name: str
    level: str | None = None
    cefr: Literal["A1", "A2", "B1", "B2", "C1", "C2", "native"] | None = None
    evidence: list[str] = Field(min_length=1)


class Certification(BaseModel):
    name: str
    issuer: str | None = None
    date: DateRange | None = None
    evidence: list[str] = Field(min_length=1)


class IdentityProfile(BaseModel):
    full_name: str | None = None
    headline: str | None = None
    location: str | None = None
    target_role: str | None = None
    presentation: str | None = None
    presentation_evidence: list[str] = Field(default_factory=list)
    # Convenience copies of candidate contacts (rules: regex + PDF link annotations).
    email: str | None = None
    phone: str | None = None
    linkedin: str | None = None
    github: str | None = None
    portfolio: str | None = None
    evidence: list[str] = Field(default_factory=list)


class Subsection(BaseModel):
    title: str
    origin: Literal["layout", "llm"]
    evidence: list[str]


class SectionOutline(BaseModel):
    kind: str
    heading: str | None
    subsections: list[Subsection] = Field(default_factory=list)
    evidence: list[str] = Field(default_factory=list)


class RawSection(BaseModel):
    kind: SectionKind | Literal["other"]
    heading: str | None
    lines: list[str]
    evidence: list[str]


class CandidateProfile(BaseModel):
    schema_version: Literal["4.1"] = "4.1"
    document_sha256: str
    identity: IdentityProfile = Field(default_factory=IdentityProfile)
    outline: list[SectionOutline] = Field(default_factory=list)
    contacts: list[Contact] = Field(default_factory=list)
    education: list[Entry] = Field(default_factory=list)
    experience: list[Entry] = Field(default_factory=list)
    projects: list[Entry] = Field(default_factory=list)
    associations: list[Entry] = Field(default_factory=list)
    skills: list[Skill] = Field(default_factory=list)
    languages: list[Language] = Field(default_factory=list)
    certifications: list[Certification] = Field(default_factory=list)
    awards: list[Certification] = Field(default_factory=list)
    summary: list[str] = Field(default_factory=list)
    other_sections: list[RawSection] = Field(default_factory=list)


# ---------- Trace ----------


class Rejection(BaseModel):
    field: str
    reason: Literal[
        "not_in_source", "outside_entry_span", "empty_item", "is_subheading", "common_word"
    ]


class SectionTrace(BaseModel):
    section_index: int
    kind: SectionKind
    resolved_kind: str
    heading: str | None
    line_count: int
    strategy: Literal["llm", "rules", "llm_classify_then_extract"]
    status: Literal["ok", "fallback_raw", "skipped"]
    model: str | None = None
    escalated: bool = False
    cache_hit: bool = False
    prompt_tokens: int = 0
    completion_tokens: int = 0
    latency_ms: float = 0
    rejections: list[Rejection] = Field(default_factory=list)
    error: str | None = None


class ExtractionTotals(BaseModel):
    sections: int
    llm_sections: int
    rules_sections: int
    fallback_sections: int
    llm_calls: int
    cache_hits: int
    provider_requests: int
    prompt_tokens: int
    completion_tokens: int
    prefill_ms: float = 0
    escalated_sections: int = 0
    rejected_values: int
    wall_ms: float


class JudgedTerm(BaseModel):
    """A term the skill judge set aside as noise (kept here, with its score, for review)."""

    term: str
    score: float = Field(ge=0, le=1)
    reason: str


class JudgeSummary(BaseModel):
    """What the skill judge decided on names outside the taxonomy, shown on the page."""

    removed: list[JudgedTerm] = Field(description="Read as noise: not used anywhere")
    kept: list[JudgedTerm] = Field(description="Outside the taxonomy, kept as skills")


def judge_summary(removed: list[JudgedTerm], kept: list[tuple[str, float]]) -> JudgeSummary | None:
    """None when the judge set nothing aside and kept nothing new (nothing to show)."""
    if not removed and not kept:
        return None
    return JudgeSummary(
        removed=removed,
        kept=[JudgedTerm(term=t, score=s, reason="compétence selon le juge") for t, s in kept],
    )


class LlmExtraction(BaseModel):
    method: Literal["sectioned-llm-v1"] = "sectioned-llm-v1"
    model: str
    prompt_version: str
    status: Literal["completed", "degraded", "unavailable"]
    profile: CandidateProfile
    sections: list[SectionTrace]
    totals: ExtractionTotals
    judged_out: list[JudgedTerm] = Field(
        default_factory=list, description="Skills the skill judge read as noise"
    )
    warnings: list[str] = Field(
        default_factory=lambda: [
            "values_verified_against_source_relationships_require_review",
            "skills_are_claims_not_proof_of_mastery",
        ]
    )
