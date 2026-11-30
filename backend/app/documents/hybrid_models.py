"""Small, extractive model contract: values must be literal substrings of evidence."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.documents.profile_models import ProfileSource
from app.documents.structured import Section, StructuredResume


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class CandidateFact(StrictModel):
    field: Literal[
        "full_name",
        "headline",
        "location",
        "presentation",
        "study_level",
        "academic_year",
        "title",
        "organization",
        "date",
        "description",
        "technology",
        "skill",
        "language",
        "certification",
        "award",
        "publication",
        "interest",
        "reference",
        "other",
    ]
    value: str = Field(min_length=1, max_length=2000)
    block_id: str
    quote: str = Field(min_length=1, max_length=4000)
    assertion: Literal["mentioned", "used", "learning", "desired", "negated", "uncertain"]


class CandidateSection(StrictModel):
    section: Literal[
        "identity",
        "education",
        "experience",
        "projects",
        "associations",
        "skills",
        "languages",
        "certifications",
        "awards",
        "publications",
        "interests",
        "references",
        "unclassified",
    ]
    facts: list[CandidateFact] = Field(min_length=1, max_length=100)


class CandidateRegion(StrictModel):
    section: Section
    line_ids: list[str] = Field(min_length=1, max_length=400)
    heading_line_ids: list[str] = Field(default_factory=list, max_length=20)
    entry_key: str | None = Field(default=None, max_length=80)


class ResolutionDecision(StrictModel):
    kind: Literal["region", "section", "entry", "value"]
    status: Literal["accepted", "rejected", "unresolved", "retained"]
    reason: str
    line_ids: list[str] = Field(default_factory=list)
    baseline: list[str] = Field(default_factory=list)
    proposed: str = ""


class InferenceUsage(StrictModel):
    prompt_eval_count: int | None = None
    eval_count: int | None = None
    total_duration: int | None = None
    load_duration: int | None = None


class CandidateExtraction(StrictModel):
    sections: list[CandidateSection] = Field(max_length=100)
    regions: list[CandidateRegion] = Field(default_factory=list, max_length=100)

    @model_validator(mode="after")
    def bound_total_facts(self) -> "CandidateExtraction":
        if sum(len(section.facts) for section in self.sections) > 300:
            raise ValueError("Too many proposed facts")
        if sum(len(region.line_ids) for region in self.regions) > 3000:
            raise ValueError("Too many proposed line assignments")
        return self


class GroundedFact(CandidateFact):
    source: ProfileSource
    context: str
    review_required: Literal[True] = True
    value_method: Literal["literal", "explicit_label_removed"] = "literal"


class GroundedEntry(StrictModel):
    id: str
    facts: list[GroundedFact]
    grouping_method: Literal["document_hierarchy", "model_proposed"]


class GroundedSection(StrictModel):
    section: str
    facts: list[GroundedFact]
    entries: list[GroundedEntry] = Field(default_factory=list)
    relationship_status: Literal["model_proposed_requires_review"] = (
        "model_proposed_requires_review"
    )


class NerEntity(StrictModel):
    label: str
    value: str
    source: ProfileSource


class HybridReport(StrictModel):
    schema_version: Literal["3.0"] = "3.0"
    status: Literal["review_required", "unavailable", "input_too_long"]
    model: str
    ner_model: str
    prompt_version: Literal["hybrid-v6"] = "hybrid-v6"
    entities: list[NerEntity] = Field(default_factory=list)
    sections: list[GroundedSection] = Field(default_factory=list)
    rejected_fact_count: int = 0
    warnings: list[str] = Field(default_factory=list)
    duration_ms: float = 0
    proposed_regions: list[CandidateRegion] = Field(default_factory=list)
    decisions: list[ResolutionDecision] = Field(default_factory=list)
    usage: InferenceUsage | None = None
    resolved_structure: StructuredResume | None = Field(default=None, exclude=True)
