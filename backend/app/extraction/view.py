"""Two outputs of one extraction.

- ``build_result``: the clean CV as it reads — sections in document order, each item one
  object (title, organization, location, dates, description, technologies). No line IDs,
  no traces. Every item carries a ``ref`` ('experience.0') to ask for its details.
- ``build_details``: backend verification of the same analysis — for one ``ref`` (or all),
  the full values, which source lines prove them (text, page, bbox, font), which fields came
  from the model or from a rule, what was rejected, and the model call trace.
"""

from typing import Any, Literal

from pydantic import BaseModel, Field

from app.documents.layout import LayoutLine
from app.extraction.models import (
    Certification,
    DateRange,
    Entry,
    JudgeSummary,
    LlmExtraction,
    SectionOutline,
    SectionTrace,
    judge_summary,
)

ENTRY_KINDS = ("education", "experience", "projects", "associations")


# ---------------------------------------------------------------- clean result


class Dates(BaseModel):
    text: str
    start: str | None = None
    end: str | None = None
    current: bool | None = None


class Item(BaseModel):
    ref: str = Field(description="Pass to /details?ref=… to verify this item")
    title: str | None = None
    organization: str | None = None
    location: str | None = None
    dates: Dates | None = None
    description: list[str] | None = Field(default=None, description="One string per bullet")
    technologies: list[str] | None = None


class Group(BaseModel):
    title: str
    items: list[Item]


class Language(BaseModel):
    ref: str
    name: str
    level: str | None = None
    cefr: str | None = None


class CertificationItem(BaseModel):
    ref: str
    name: str
    issuer: str | None = None
    date: Dates | None = None


class Section(BaseModel):
    ref: str
    title: str | None
    type: str
    items: list[Item] | None = None
    subsections: list[Group] | None = None
    skills: dict[str, list[str]] | None = Field(
        default=None, description="Category -> skill names ('Autres' when uncategorised)"
    )
    languages: list[Language] | None = None
    certifications: list[CertificationItem] | None = None
    text: list[str] | None = None


class Candidate(BaseModel):
    ref: Literal["candidate"] = "candidate"
    full_name: str | None = None
    headline: str | None = None
    location: str | None = None
    target_role: str | None = None
    presentation: str | None = None
    email: str | None = None
    phone: str | None = None
    linkedin: str | None = None
    github: str | None = None
    portfolio: str | None = None


class CvResult(BaseModel):
    document_id: str
    status: Literal["completed", "degraded", "unavailable"]
    model: str
    details_url: str
    candidate: Candidate
    sections: list[Section]
    skill_judge: JudgeSummary | None = Field(
        default=None, description="Skills the judge removed as noise or kept (outside taxonomy)"
    )
    kept: bool = Field(
        default=False,
        description="True: saved in the local database until replaced or deleted; "
        "False: kept in memory only (expires)",
    )


def _dates(value: DateRange | None) -> Dates | None:
    if value is None:
        return None
    return Dates(text=value.raw, start=value.start, end=value.end, current=value.is_current or None)


def _item(entry: Entry, ref: str) -> Item:
    return Item(
        ref=ref,
        title=entry.title,
        organization=entry.organization,
        location=entry.location,
        dates=_dates(entry.dates),
        description=entry.highlights or None,
        technologies=entry.technologies or None,
    )


def _owner(evidence: list[str], outline: list[SectionOutline], kinds: set[str]) -> int | None:
    """Index of the outline section that holds this evidence (same kind first)."""
    for index, section in enumerate(outline):
        if section.kind in kinds and evidence and evidence[0] in section.evidence:
            return index
    return next((i for i, s in enumerate(outline) if s.kind in kinds), None)


def _certification(value: Certification, ref: str) -> CertificationItem:
    return CertificationItem(ref=ref, name=value.name, issuer=value.issuer, date=_dates(value.date))


def build_result(extraction: LlmExtraction, document_id: str, details_url: str) -> CvResult:
    profile = extraction.profile
    outline = profile.outline
    sections = [
        Section(ref=f"section.{index}", title=s.heading, type=s.kind)
        for index, s in enumerate(outline)
    ]

    for kind in ENTRY_KINDS:
        for position, entry in enumerate(getattr(profile, kind)):
            owner = _owner(entry.evidence, outline, {kind})
            if owner is None:
                continue
            section, item = sections[owner], _item(entry, f"{kind}.{position}")
            if entry.subsection:
                groups = section.subsections = section.subsections or []
                group = next((g for g in groups if g.title == entry.subsection), None)
                if group is None:
                    groups.append(group := Group(title=entry.subsection, items=[]))
                group.items.append(item)
            else:
                section.items = (section.items or []) + [item]

    for skill in profile.skills:
        owner = _owner(skill.evidence, outline, {"skills"})
        if owner is not None:
            categories = sections[owner].skills = sections[owner].skills or {}
            categories.setdefault(skill.category or "Autres", []).append(skill.name)

    for position, language in enumerate(profile.languages):
        owner = _owner(language.evidence, outline, {"languages"})
        if owner is not None:
            sections[owner].languages = (sections[owner].languages or []) + [
                Language(
                    ref=f"languages.{position}",
                    name=language.name,
                    level=language.level,
                    cefr=language.cefr,
                )
            ]

    for field, kind in (("certifications", "certifications"), ("awards", "awards")):
        for position, value in enumerate(getattr(profile, field)):
            owner = _owner(value.evidence, outline, {kind})
            if owner is not None:
                sections[owner].certifications = (sections[owner].certifications or []) + [
                    _certification(value, f"{field}.{position}")
                ]

    for raw in profile.other_sections:
        owner = _owner(raw.evidence, outline, {raw.kind, "unknown", "other"})
        if owner is not None:
            sections[owner].text = raw.lines
    summary = next((s for s in sections if s.type == "summary"), None)
    if summary is not None and profile.summary:
        summary.text = profile.summary

    identity = profile.identity
    candidate = Candidate(**identity.model_dump(include=set(Candidate.model_fields) - {"ref"}))
    # Contact-only sections are shown on the candidate, not repeated as empty sections.
    shown = [s for s in sections if s.type not in {"contact"} and _has_content(s)]
    judged = judge_summary(
        extraction.judged_out,
        [(s.name, s.skill_score) for s in profile.skills if s.skill_score is not None],
    )
    return CvResult(
        skill_judge=judged,
        document_id=document_id,
        status=extraction.status,
        model=extraction.model,
        details_url=details_url,
        candidate=candidate,
        sections=shown,
    )


def _has_content(section: Section) -> bool:
    return any(
        getattr(section, field)
        for field in ("items", "subsections", "skills", "languages", "certifications", "text")
    )


# ---------------------------------------------------------------- details


class SourceLine(BaseModel):
    id: str
    page: int
    text: str
    bbox: tuple[float, float, float, float]
    font_size: float
    bold: bool
    column: int


class SectionDetails(BaseModel):
    ref: str
    title: str | None
    type: str
    subsections: list[str]
    trace: SectionTrace | None
    lines: list[SourceLine]


class ItemDetails(BaseModel):
    ref: str
    section_ref: str | None
    value: dict[str, Any] = Field(description="Full stored value, evidence and origins included")
    origins: dict[str, str] = Field(
        default_factory=dict, description="Per field: 'llm' (model, verified) or 'rule' (code)"
    )
    source_lines: list[SourceLine]
    section_trace: SectionTrace | None


class CvDetails(BaseModel):
    document_id: str
    model: str
    prompt_version: str
    status: Literal["completed", "degraded", "unavailable"]
    warnings: list[str]
    totals: dict[str, Any]
    item: ItemDetails | None = None
    sections: list[SectionDetails] | None = None


class UnknownRef(ValueError):
    pass


def _source(lines: dict[str, LayoutLine], ids: list[str]) -> list[SourceLine]:
    return [
        SourceLine(
            id=line.id,
            page=line.page,
            text=line.text,
            bbox=line.bbox,
            font_size=line.font_size,
            bold=line.bold,
            column=line.column,
        )
        for line_id in ids
        if (line := lines.get(line_id)) is not None
    ]


def _traces(extraction: LlmExtraction) -> list[SectionTrace | None]:
    """Outline index -> its model trace (the outline skips the header section)."""
    traces = [t for t in extraction.sections if t.kind != "header"]
    outline = extraction.profile.outline
    return [traces[i] if i < len(traces) else None for i in range(len(outline))]


def build_details(
    extraction: LlmExtraction,
    lines: dict[str, LayoutLine],
    document_id: str,
    ref: str | None,
) -> CvDetails:
    profile = extraction.profile
    traces = _traces(extraction)
    report = CvDetails(
        document_id=document_id,
        model=extraction.model,
        prompt_version=extraction.prompt_version,
        status=extraction.status,
        warnings=list(extraction.warnings),
        totals=extraction.totals.model_dump(),
    )
    sections = [
        SectionDetails(
            ref=f"section.{index}",
            title=section.heading,
            type=section.kind,
            subsections=[s.title for s in section.subsections],
            trace=traces[index],
            lines=_source(lines, section.evidence),
        )
        for index, section in enumerate(profile.outline)
    ]
    if ref is None:
        report.sections = sections
        return report

    if ref.startswith("section."):
        index = _index(ref, len(sections))
        report.sections = [sections[index]]
        return report

    if ref == "candidate":
        identity = profile.identity
        evidence = identity.evidence + identity.presentation_evidence
        report.item = ItemDetails(
            ref=ref,
            section_ref=None,
            value=identity.model_dump(),
            source_lines=_source(lines, evidence),
            section_trace=next((t for t in extraction.sections if t.kind == "header"), None),
        )
        return report

    field, _, _ = ref.partition(".")
    values = getattr(profile, field, None) if field in _ITEM_FIELDS else None
    if not isinstance(values, list):
        raise UnknownRef(ref)
    value = values[_index(ref, len(values))]
    kinds = {_ITEM_FIELDS[field]}
    owner = _owner(value.evidence, profile.outline, kinds)
    report.item = ItemDetails(
        ref=ref,
        section_ref=f"section.{owner}" if owner is not None else None,
        value=value.model_dump(),
        origins=dict(getattr(value, "origins", {})),
        source_lines=_source(lines, value.evidence),
        section_trace=traces[owner] if owner is not None else None,
    )
    return report


_ITEM_FIELDS = {
    "education": "education",
    "experience": "experience",
    "projects": "projects",
    "associations": "associations",
    "skills": "skills",
    "languages": "languages",
    "certifications": "certifications",
    "awards": "awards",
}


def _index(ref: str, size: int) -> int:
    _, _, number = ref.partition(".")
    if not number.isdigit() or int(number) >= size:
        raise UnknownRef(ref)
    return int(number)
