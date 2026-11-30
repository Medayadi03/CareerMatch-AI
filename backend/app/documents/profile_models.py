"""Versioned CV contract. Every non-null extracted value must retain its sources."""

from typing import Literal

from pydantic import BaseModel, Field, model_validator


class ProfileSource(BaseModel):
    kind: Literal["text", "pdf_link"]
    page: int = Field(ge=1)
    reference_id: str
    quote: str
    start: int | None = Field(default=None, ge=0)
    end: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def validate_span(self) -> "ProfileSource":
        if self.kind == "text" and (
            self.start is None or self.end is None or self.end <= self.start
        ):
            raise ValueError("Text sources require non-empty character spans")
        if self.kind == "pdf_link" and (self.start is not None or self.end is not None):
            raise ValueError("Link sources do not use text offsets")
        return self


class ProfileFact(BaseModel):
    value: str
    sources: list[ProfileSource] = Field(min_length=1)
    method: Literal["explicit_label", "pattern", "section_context", "heuristic", "local_llm"]
    review_required: bool = True


ContactKind = Literal["email", "phone", "linkedin", "github", "portfolio", "website"]


class Contact(ProfileFact):
    kind: ContactKind
    association: Literal["candidate_contact", "document_mention"]


class TechnologyFact(ProfileFact):
    interpretation: Literal["mention_only"] = "mention_only"
    context: ProfileSource
    assertion: Literal["mentioned", "used", "learning", "desired", "negated", "uncertain"] = (
        "mentioned"
    )
    assertion_method: Literal["not_interpreted", "local_llm"] = "not_interpreted"


class Identity(BaseModel):
    full_name: ProfileFact | None = None
    headline: ProfileFact | None = None
    location: ProfileFact | None = None
    presentation: list[ProfileFact] = Field(default_factory=list)
    study_level: list[ProfileFact] = Field(default_factory=list)
    academic_years: list[ProfileFact] = Field(default_factory=list)
    objectives: list[ProfileFact] = Field(default_factory=list)
    target_technologies: list[TechnologyFact] = Field(default_factory=list)


class ResumeEntry(BaseModel):
    id: str
    title: ProfileFact | None = None
    organization: ProfileFact | None = None
    location: ProfileFact | None = None
    dates: list[ProfileFact] = Field(default_factory=list)
    description: list[ProfileFact] = Field(default_factory=list)
    technologies: list[TechnologyFact] = Field(default_factory=list)
    links: list[Contact] = Field(default_factory=list)
    sources: list[ProfileSource] = Field(min_length=1)
    grouping_method: Literal["document_hierarchy"] = "document_hierarchy"
    review_required: bool = True


class ResumeProfile(BaseModel):
    schema_version: Literal["3.0"] = "3.0"
    extractor: Literal["hierarchical-profile-v1"] = "hierarchical-profile-v1"
    document_sha256: str
    parser: str
    identity: Identity = Field(default_factory=Identity)
    contacts: list[Contact] = Field(default_factory=list)
    education: list[ResumeEntry] = Field(default_factory=list)
    experience: list[ResumeEntry] = Field(default_factory=list)
    projects: list[ResumeEntry] = Field(default_factory=list)
    associations: list[ResumeEntry] = Field(default_factory=list)
    skills: list[ProfileFact] = Field(default_factory=list)
    languages: list[ProfileFact] = Field(default_factory=list)
    certifications: list[ProfileFact] = Field(default_factory=list)
    awards: list[ProfileFact] = Field(default_factory=list)
    publications: list[ProfileFact] = Field(default_factory=list)
    interests: list[ProfileFact] = Field(default_factory=list)
    references: list[ProfileFact] = Field(default_factory=list)
    unclassified: list[ProfileFact] = Field(default_factory=list)
    warnings: list[str] = Field(
        default_factory=lambda: [
            "heuristic_profile_requires_review",
            "missing_values_are_not_absence_of_skill",
            "technology_mentions_are_not_mastery",
        ]
    )
