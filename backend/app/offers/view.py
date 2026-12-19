"""Two outputs of one offer analysis, like the CV.

- ``build_offer_result``: what the employer asks for, as plain lists
  (mandatory_skills = [x, y, z], preferred_skills, project_technologies,
  education_requirements, responsibilities, deliverables).
- ``build_offer_details``: for one requirement (``ref`` = its name), the offer line that
  states it, why it is mandatory/optional, and the model calls with their rejections.
"""

from typing import Literal

from pydantic import BaseModel, Field

from app.documents.layout import LayoutLine
from app.documents.ocr import OcrInfo
from app.extraction.grounding import norm
from app.extraction.models import JudgeSummary, judge_summary
from app.offers.models import OfferCall, OfferExtraction, Requirement


class LanguageAsked(BaseModel):
    name: str
    level: str | None = None
    strength: str


class Position(BaseModel):
    title: str | None = None
    company: str | None = None
    location: str | None = None
    contract_type: str | None = None
    duration: str | None = None
    work_mode: str | None = None
    experience: str | None = None
    min_years: int | None = None


class OfferResult(BaseModel):
    """The offer as six plain lists, always present ([] when the offer says nothing)."""

    offer_id: str
    source_type: Literal["texte", "pdf", "image"]
    status: Literal["completed", "degraded", "unavailable"]
    details_url: str
    mandatory_skills: list[str] = Field(description="Technical skills the offer requires")
    preferred_skills: list[str] = Field(description="'Un plus', 'souhaité', 'atouts'")
    project_technologies: list[str] = Field(
        description="Technologies named in the missions, not stated as a requirement"
    )
    education_requirements: list[str]
    responsibilities: list[str]
    deliverables: list[str]
    constraints: list[str] = Field(
        description="Availability, licence, agreement, mobility, work permit: not skills"
    )
    position: Position | None = Field(default=None, description="Title, company, place...")
    languages: list[LanguageAsked] | None = None
    soft_skills: list[str] | None = None
    domains: list[str] | None = None
    certifications: list[str] | None = None
    warnings: list[str] | None = Field(
        default=None, description="E.g. an image read with a low OCR confidence"
    )
    skill_judge: JudgeSummary | None = Field(
        default=None, description="Requirements the judge removed as noise or kept"
    )


def ocr_warnings(info: OcrInfo | None) -> list[str] | None:
    if info is None:
        return None
    warnings: list[str] = []
    if info.unconfirmed:
        warnings.append(
            "Technologie(s) lue(s) par le modèle de vision mais non confirmée(s) par la "
            "seconde lecture (Tesseract) : "
            + ", ".join(info.unconfirmed)
            + ". Elles sont affichées « à confirmer » sans compter dans le score : "
            "vérifiez qu'elles figurent bien sur la capture."
        )
    if info.witness_only:
        warnings.append(
            "Technologie(s) lue(s) par Tesseract seulement, absente(s) du texte retenu : "
            + ", ".join(info.witness_only)
            + ". Vérifiez la capture ; si elles y figurent, collez l'offre en texte."
        )
    if info.vision_error:
        warnings.append(
            "Modèle de vision indisponible : image lue par Tesseract seul, moins fiable sur "
            "une capture floue."
        )
    if info.vision_model:
        # Tesseract's confidence describes the witness text, not the text analysed.
        return warnings or None
    if info.mean_confidence is not None and info.mean_confidence < 75:
        warnings.append(
            f"Image lue avec une confiance OCR moyenne de {info.mean_confidence:.0f}/100 : "
            "vérifiez le résultat, ou envoyez une capture plus nette."
        )
    if info.unverified:
        warnings.append(
            "Technologie(s) non reconnue(s), peut-être mal lue(s) sur la capture : "
            + ", ".join(info.unverified)
            + ". Elles sont affichées sans compter dans le score : vérifiez l'orthographe."
        )
    if info.low_confidence_lines:
        warnings.append(
            f"{len(info.low_confidence_lines)} ligne(s) peu lisible(s) : voir details.ocr."
        )
    return warnings or None


def role_notes(extraction: OfferExtraction) -> list[str]:
    """Headings outside the vocabulary that the local agent named: shown, so a wrong role
    can be seen ('Vos réalisations' read as missions)."""
    if not extraction.section_roles:
        return []
    named = ", ".join(
        f"« {heading} » → {ROLE_LABELS.get(role, role)}"
        for heading, role in extraction.section_roles.items()
    )
    return [f"Intitulés interprétés par le modèle local : {named}."]


ROLE_LABELS = {
    "missions": "missions",
    "required_skills": "compétences requises",
    "preferred_skills": "atouts",
    "stack": "technologies du projet",
    "context": "contexte",
    "company": "entreprise",
    "deliverables": "livrables",
    "practical": "infos pratiques",
    "benefits": "avantages",
}


def _names(requirements: list[Requirement], *strengths: str) -> list[str]:
    """Normalized names ('JS' -> 'JavaScript'), one per skill."""
    return [r.normalized or r.name for r in requirements if r.strength in strengths]


def build_offer_result(extraction: OfferExtraction, offer_id: str, details_url: str) -> OfferResult:
    profile = extraction.profile
    by_category: dict[str, list[Requirement]] = {}
    for requirement in profile.requirements:
        by_category.setdefault(requirement.category, []).append(requirement)
    technical = by_category.get("technical", []) + by_category.get("other", [])

    def others(category: str) -> list[str] | None:
        return [r.normalized or r.name for r in by_category.get(category, [])] or None

    position = Position(
        title=profile.title,
        company=profile.company,
        location=profile.location,
        contract_type=profile.contract_type,
        duration=profile.duration,
        work_mode=profile.work_mode,
        experience=profile.experience,
        min_years=profile.experience_years_min,
    )
    return OfferResult(
        offer_id=offer_id,
        source_type=extraction.source_type,
        status=extraction.status,
        details_url=details_url,
        mandatory_skills=_names(technical, "mandatory"),
        preferred_skills=_names(technical, "optional"),
        project_technologies=_names(technical, "mentioned"),
        education_requirements=[profile.education] if profile.education else [],
        responsibilities=profile.responsibilities,
        deliverables=profile.deliverables,
        constraints=profile.constraints,
        position=position if position.model_dump(exclude_none=True) else None,
        languages=[
            LanguageAsked(name=r.normalized or r.name, level=r.level, strength=r.strength)
            for r in by_category.get("language", [])
        ]
        or None,
        soft_skills=others("soft_skill"),
        domains=others("domain"),
        certifications=others("certification"),
        warnings=(ocr_warnings(extraction.ocr) or []) + role_notes(extraction) or None,
        skill_judge=judge_summary(
            extraction.judged_out,
            [(r.name, r.skill_score) for r in profile.requirements if r.skill_score is not None],
        ),
    )


class SourceLine(BaseModel):
    id: str
    text: str


class SectionDetails(BaseModel):
    kind: str
    heading: str | None
    lines: list[SourceLine]


class OfferDetails(BaseModel):
    offer_id: str
    source_type: Literal["texte", "pdf", "image"]
    model: str
    prompt_version: str
    status: Literal["completed", "degraded", "unavailable"]
    totals: dict[str, float | int]
    header: dict[str, str | int | None]
    requirement: Requirement | None = Field(
        default=None, description="With ?ref=<name>: the requirement, its source and reason"
    )
    requirements: list[Requirement] | None = None
    sections: list[SectionDetails]
    calls: list[OfferCall]
    ocr: OcrInfo | None = None


class UnknownRequirement(ValueError):
    pass


def build_offer_details(
    extraction: OfferExtraction, lines: dict[str, LayoutLine], offer_id: str, ref: str | None
) -> OfferDetails:
    profile = extraction.profile
    report = OfferDetails(
        offer_id=offer_id,
        source_type=extraction.source_type,
        model=extraction.model,
        prompt_version=extraction.prompt_version,
        status=extraction.status,
        totals=extraction.totals.model_dump(),
        header=profile.model_dump(
            include={
                "title",
                "company",
                "location",
                "contract_type",
                "duration",
                "work_mode",
                "experience",
                "experience_years_min",
                "education",
            }
        ),  # fmt: skip
        sections=[
            SectionDetails(
                kind=section.kind,
                heading=section.heading,
                lines=[
                    SourceLine(id=line_id, text=lines[line_id].text)
                    for line_id in section.evidence
                    if line_id in lines
                ],
            )
            for section in profile.sections
        ],
        calls=extraction.calls,
        ocr=extraction.ocr,
    )
    if ref is None:
        report.requirements = profile.requirements
        return report
    match = next(
        (
            r
            for r in profile.requirements
            if norm(ref) in {norm(r.name), norm(r.normalized or ""), *map(norm, r.aliases)}
        ),
        None,
    )
    if match is None:
        raise UnknownRequirement(ref)
    report.requirement = match
    return report
