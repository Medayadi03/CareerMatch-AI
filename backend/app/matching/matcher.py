"""CV <-> offer coverage and score. Deterministic, 0 tokens, every value explained.

For each requirement of the offer, the strongest evidence in the CV:
  used         named in an experience/project/activity (technologies or text)   1.0
  via_domain   the offer names a field ('Deep Learning') practised with tools    0.8
  listed       only in the skills section, or studied in a degree                0.6
  transferable not present, but a same-family tool is used (TensorFlow ~ PyTorch) 0.5
  learning     declared as being learned                                         0.3
  missing                                                                        0
Requirement score = sum(weight x coverage) / sum(weight), weights mandatory 3, optional 1,
mentioned 0.5. Each requirement counts once.
Domain alignment = share of the offer's domains (weighted the same way) where the candidate
has practised (1) or declared (0.5) skills: a cybersecurity student with a SOC internship
fits a SOC offer even without its exact tool list (measured: 9/100 without this term).
Score = 80 % requirement score + 20 % domain alignment. Soft skills are not scored (a CV
cannot prove them); they become interview questions. Not a hiring probability (AGENTS.md).
"""

import re
from dataclasses import dataclass, field
from datetime import date
from typing import Literal

from app.extraction.grounding import cefr_level, norm
from app.extraction.models import CandidateProfile, Entry
from app.matching.models import (
    Coverage,
    CvEvidence,
    DomainFit,
    ExperienceFit,
    LanguageMatch,
    MatchReport,
    RequirementMatch,
    Status,
    Verdict,
)
from app.matching.taxonomy import (
    DOMAINS,
    TAXONOMY_VERSION,
    canonical,
    concept_domain,
    domain_of,
    lineage,
    spellings,
    substitutes,
)
from app.offers.models import OfferProfile, Requirement

WEIGHT = {"mandatory": 3.0, "optional": 1.0, "mentioned": 0.5}
COVERAGE: dict[Status, float] = {
    "used": 1.0,
    "via_domain": 0.8,
    "listed": 0.6,
    "transferable": 0.5,
    "learning": 0.3,
    "missing": 0.0,
}
Level = Literal["used", "listed", "learning"]
DOMAIN_CREDIT = {"pratiqué": 1.0, "déclaré": 0.5, "absent": 0.0}
RANK: dict[Level, int] = {"used": 3, "listed": 2, "learning": 1}
# Too ambiguous to find in free text ('C', 'R', 'Go', 'agents'): only from tool lists.
TEXT_SCAN_EXCLUDED = {"C", "R", "Go", "agents", "REST", "SOC", "Express", "réseaux", "S3"}
TEXT_PATTERNS = [
    (re.compile(rf"(?<!\w){re.escape(spelling)}(?!\w)"), name)
    for names in DOMAINS.values()
    for name in names
    if name not in TEXT_SCAN_EXCLUDED
    for spelling in spellings(name)
    if len(spelling) > 1
]
CEFR_ORDER = ["A1", "A2", "B1", "B2", "C1", "C2", "native"]
# Spoken-level words in offers -> minimum CEFR level they imply.
LEVEL_WORDS = {
    "notions": "A2", "basic": "A2", "intermediaire": "B1", "intermediate": "B1",
    "courant": "B2", "courants": "B2", "fluent": "B2", "professionnel": "B2",
    "professional": "B2", "technique": "B1", "bilingue": "C1", "natif": "native",
    "native": "native",
}  # fmt: skip
LANGUAGE_NAMES = {
    "anglais": "english", "english": "english", "francais": "french", "french": "french",
    "arabe": "arabic", "arabic": "arabic", "allemand": "german", "german": "german",
    "espagnol": "spanish", "spanish": "spanish", "italien": "italian", "italian": "italian",
}  # fmt: skip


@dataclass
class Practice:
    name: str
    level: Level
    evidence: list[CvEvidence] = field(default_factory=list)


def _label(entry: Entry) -> str:
    label = f"« {entry.title or entry.organization or 'sans titre'} »"
    if entry.organization and entry.title:
        label += f" @ {entry.organization}"
    if entry.dates:
        label += f" ({entry.dates.raw})"
    return label


def index_cv(profile: CandidateProfile) -> dict[str, Practice]:
    """Every skill of the CV with its strongest evidence (used > listed > learning)."""
    practices: dict[str, Practice] = {}

    def add(name: str, level: Level, evidence: CvEvidence) -> None:
        key = norm(canonical(name))
        current = practices.get(key)
        if current is None:
            practices[key] = Practice(canonical(name), level, [evidence])
            return
        if RANK[level] > RANK[current.level]:
            current.level = level
            current.evidence.insert(0, evidence)
        elif evidence.ref not in {e.ref for e in current.evidence}:
            current.evidence.append(evidence)

    for kind in ("experience", "projects", "associations", "education"):
        for position, entry in enumerate(getattr(profile, kind)):
            # Courses of a degree are studied, not practised.
            level: Level = "listed" if kind == "education" else "used"
            evidence = CvEvidence(ref=f"{kind}.{position}", label=_label(entry))
            names = {canonical(t) for t in entry.technologies}
            text = norm(" ".join([entry.title or "", *entry.highlights]))
            names |= {name for pattern, name in TEXT_PATTERNS if pattern.search(text)}
            for name in names:
                add(name, level, evidence)
    for position, skill in enumerate(profile.skills):
        level = "learning" if skill.assertion == "learning" else "listed"
        label = f"compétence « {skill.name} »" + (f" ({skill.category})" if skill.category else "")
        add(skill.name, level, CvEvidence(ref=f"skills.{position}", label=label))
    return practices


def _domains_of(name: str) -> list[str]:
    domain = concept_domain(name) or domain_of(name)
    return lineage(domain) if domain else []


def match_requirement(requirement: Requirement, cv: dict[str, Practice]) -> RequirementMatch:
    name = canonical(requirement.name)
    status: Status = "missing"
    via: list[str] = []
    evidence: list[CvEvidence] = []
    practice = cv.get(norm(name))
    concept = concept_domain(name)
    if practice is not None:
        status, evidence = practice.level, practice.evidence[:3]
    if concept and status not in {"used"}:
        # 'Deep Learning' asked: PyTorch used in a project proves practice of the field.
        in_field = [p for p in cv.values() if concept in _domains_of(p.name) and p.name != name]
        used = [p for p in in_field if p.level == "used"]
        if used:
            status, via = "via_domain", [p.name for p in used[:4]]
            evidence = [e for p in used[:2] for e in p.evidence[:1]]
    if status == "missing":
        for other in substitutes(name):
            substitute = cv.get(norm(other))
            if substitute is not None and substitute.level in {"used", "listed"}:
                status, via, evidence = "transferable", [substitute.name], substitute.evidence[:2]
                break
    evidence = list({e.ref: e for e in evidence}.values())  # one project cited once
    coverage = COVERAGE[status]
    if status == "transferable" and cv[norm(via[0])].level == "listed":
        coverage = 0.3
    return RequirementMatch(
        name=requirement.name,
        canonical=name,
        strength=requirement.strength,
        domain=concept or domain_of(name),
        status=status,
        coverage=coverage,
        via=via,
        evidence=evidence,
        offer_source=requirement.source,
    )


def _required_cefr(level: str | None) -> str | None:
    if not level:
        return None
    return cefr_level(level) or LEVEL_WORDS.get(norm(level))


def match_language(requirement: Requirement, profile: CandidateProfile) -> LanguageMatch:
    key = LANGUAGE_NAMES.get(norm(requirement.name), norm(requirement.name))
    spoken = next(
        (lang for lang in profile.languages if LANGUAGE_NAMES.get(norm(lang.name)) == key), None
    )
    required = _required_cefr(requirement.level)
    status: Literal["met", "below", "level_unknown", "missing"]
    if spoken is None:
        status, coverage = "missing", 0.0
    elif required is None:
        status, coverage = "met", 1.0
    elif spoken.cefr is None:
        status, coverage = "level_unknown", 0.8
    elif CEFR_ORDER.index(spoken.cefr) >= CEFR_ORDER.index(required):
        status, coverage = "met", 1.0
    else:
        status, coverage = "below", 0.5
    return LanguageMatch(
        name=requirement.name,
        strength=requirement.strength,
        required_level=requirement.level,
        cv_level=(spoken.level or spoken.cefr) if spoken else None,
        status=status,
        coverage=coverage,
    )


def _month(value: str | None, end: bool) -> int | None:
    if not value:
        return None
    year, _, month = value.partition("-")
    return int(year) * 12 + (int(month) if month else (12 if end else 1))


def experience_months(profile: CandidateProfile, today: date | None = None) -> int:
    """Merged experience periods in months (overlaps counted once)."""
    now = today or date.today()
    periods: list[tuple[int, int]] = []
    for entry in profile.experience:
        if entry.dates is None:
            continue
        start = _month(entry.dates.start, end=False)
        stop = (
            now.year * 12 + now.month
            if entry.dates.is_current
            else _month(entry.dates.end or entry.dates.start, end=True)
        )
        if start is not None and stop is not None and stop >= start:
            periods.append((start, stop))
    total, last = 0, -1
    for start, stop in sorted(periods):
        start = max(start, last + 1)
        if stop >= start:
            total += stop - start + 1
            last = stop
    return total


def _verdict(score: int, mandatory: Coverage) -> Verdict:
    verdict: Verdict = (
        "fort" if score >= 75 else "bon" if score >= 55 else "partiel" if score >= 35 else "faible"
    )
    # Missing most of what is mandatory caps the verdict, whatever the extras.
    if mandatory.total and mandatory.covered / mandatory.total < 0.5 and verdict in {"fort", "bon"}:
        verdict = "partiel"
    return verdict


def match(offer: OfferProfile, cv: CandidateProfile, today: date | None = None) -> MatchReport:
    practices = index_cv(cv)
    requirements: list[RequirementMatch] = []
    languages: list[LanguageMatch] = []
    soft: list[str] = []
    for requirement in offer.requirements:
        if requirement.category == "soft_skill":
            soft.append(requirement.name)
        elif requirement.category == "language":
            languages.append(match_language(requirement, cv))
        else:
            requirements.append(match_requirement(requirement, practices))

    scored = [(r.strength, r.coverage) for r in requirements]
    scored += [(lang.strength, lang.coverage) for lang in languages]
    total = sum(WEIGHT[s] for s, _ in scored)
    requirement_score = sum(WEIGHT[s] * c for s, c in scored) / total if total else 0.0

    def coverage(strength: str) -> Coverage:
        values = [c for s, c in scored if s == strength]
        return Coverage(covered=round(sum(values), 2), total=len(values))

    mandatory, optional = coverage("mandatory"), coverage("optional")

    # Domains: what the offer is about vs where the candidate has practised.
    offer_domains: dict[str, tuple[float, list[str]]] = {}
    for item in requirements:
        if item.domain:
            weight, names = offer_domains.get(item.domain, (0.0, []))
            offer_domains[item.domain] = (weight + WEIGHT[item.strength], names + [item.canonical])
    practised: dict[str, tuple[str, list[str]]] = {}
    for practice in practices.values():
        for domain in _domains_of(practice.name):
            level, names = practised.get(domain, ("déclaré", []))
            if practice.level == "used":
                level = "pratiqué"
            if practice.level != "learning":
                practised[domain] = (level, names + [practice.name])
    domains = [
        DomainFit(
            domain=domain,
            offer_weight=weight,
            offer_skills=names,
            candidate=practised[domain][0] if domain in practised else "absent",
            candidate_skills=practised.get(domain, ("", []))[1][:6],
        )
        for domain, (weight, names) in sorted(offer_domains.items(), key=lambda d: -d[1][0])
    ]
    domain_total = sum(d.offer_weight for d in domains)
    alignment = (
        sum(d.offer_weight * DOMAIN_CREDIT[d.candidate] for d in domains) / domain_total
        if domain_total
        else requirement_score
    )
    score = round(100 * (0.8 * requirement_score + 0.2 * alignment)) if total else 0
    other = [
        d
        for d, (level, _) in practised.items()
        if d not in offer_domains and level == "pratiqué" and d != "Langages"
    ]

    months = experience_months(cv, today)
    years = offer.experience_years_min
    experience = ExperienceFit(
        required_text=offer.experience,
        required_years=years,
        candidate_months=months,
        status="not_required" if years is None else "met" if months >= 12 * years else "below",
    )
    latest = next(iter(cv.education), None)
    return MatchReport(
        taxonomy_version=TAXONOMY_VERSION,
        score=score,
        requirement_score=round(100 * requirement_score),
        domain_alignment=round(100 * alignment),
        verdict=_verdict(score, mandatory),
        mandatory=mandatory,
        optional=optional,
        requirements=requirements,
        languages=languages,
        domains=domains,
        candidate_other_domains=other,
        experience=experience,
        education_required=offer.education,
        education_candidate=_label(latest) if latest else None,
        soft_skills_to_check=soft,
    )
