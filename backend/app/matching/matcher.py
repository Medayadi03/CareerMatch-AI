"""CV <-> offer coverage and score. Deterministic, 0 tokens, every value explained.

For each requirement of the offer, the strongest evidence in the CV:
  used         named in an experience/project/activity (technologies or text)   1.0
  via_domain   the offer names a field ('Deep Learning') practised with tools    0.8
  listed       only in the skills section, or studied in a degree                0.6
  transferable not present, but a same-family tool is used (TensorFlow ~ PyTorch) 0.7
               (0.4 when that tool is only listed). User's decision 2026-12-10: a
               practised twin tool must not give a weak score; it stays below 'used'
               and is never written into the CV as the asked tool
  adaptable    not present, no same-family tool, but tools of the same field are
               practised (0.35) or of a close field (0.2): the engineer can adapt
               (user's idea, 2026-12-06); the CV still does not prove the tool
  certified    only in a certification or online course (light proof, user's
               choice 2026-12-06: smaller than a declared skill)                 0.4
  learning     declared as being learned                                         0.3
  missing                                                                        0
What is scored (skills-v4, user's choice 2026-12-06): technologies and fields only.
'Engineering', 'Software' are generic terms, listed apart; a plain phrase the taxonomy does
not know ('Stakeholder management') is shown, never scored. An offer with no technology
and no field gets no score ('non évaluable') instead of a meaningless number.
Main domain = the field of the offer's project: requirement weights summed over each
domain and its parents, plus the field named in the title (see main_domain).
Requirement score = sum(weight x coverage) / sum(weight), weights mandatory 3, optional 1,
mentioned 0.5, x1.5 for a requirement of the main domain (or one of its sub-fields).
Spoken languages count with their plain weight. Each requirement counts once.
Domain alignment = share of the offer's domains (weighted the same way) where the candidate
has practised (1) or declared (0.5) skills: a cybersecurity student with a SOC internship
fits a SOC offer even without its exact tool list (measured: 9/100 without this term).
Score = 65/25 of requirement score and domain alignment, renormalized (72 % / 28 %), + up to
5 bonus points for unscored terms the CV shows anyway ('n8n' used in
a project); an absent unscored term takes nothing off. The offer's missions are not scored
(user's decision 2026-12-09: they describe the internship's work, not what the CV must
prove; the 10 % keyword "objectives" share of 2026-12-07 was removed). Soft skills are not
scored (a CV cannot prove them); they become interview questions. Not a hiring
probability (AGENTS.md).
"""

import re
from dataclasses import dataclass, field
from datetime import date
from typing import Literal

from app.extraction.grounding import cefr_level, norm
from app.extraction.models import CandidateProfile, Entry
from app.matching.models import (
    Adaptation,
    AdaptationTip,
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
    CONCEPTS,
    DOMAIN_TOPICS,
    DOMAINS,
    FAMILIES,
    TAXONOMY_VERSION,
    canonical,
    concept_domain,
    concept_members,
    domain_of,
    lineage,
    proximity,
    requirement_kind,
    spellings,
    substitutes,
)
from app.offers.models import OfferProfile, Requirement

WEIGHT = {"mandatory": 3.0, "optional": 1.0, "mentioned": 0.5}
MAIN_DOMAIN_FACTOR = 1.5
ADAPTABLE_NEAR = 0.2  # close field practised (same field: COVERAGE["adaptable"])
TRANSFERABLE_LISTED = 0.4  # twin tool only listed in the skills
ADAPT_CREDIT = {"same": 1.0, "near": 0.5}
FAMILY_MEMBERS = {name for family in FAMILIES for name in family}
# User's choice (2026-12-07): technologies first, then domains, a little for the missions.
# Without missions in the offer, their share is spread over the other two.
REQUIREMENT_SHARE, DOMAIN_SHARE = 0.65, 0.25
# Terms shown but not scored (outside the taxonomy, e.g. 'n8n'): present in the CV, they
# add a small bonus; absent, nothing is taken off. OCR names 'à confirmer' are excluded.
BONUS_MAX = 5
BONUS_CREDIT: dict[Status, float] = {
    "used": 1.0,
    "via_domain": 1.0,
    "listed": 0.5,
    "certified": 0.5,
}
COVERAGE: dict[Status, float] = {
    "used": 1.0,
    "via_domain": 0.8,
    "listed": 0.6,
    "transferable": 0.7,
    "certified": 0.4,
    "adaptable": 0.35,
    "learning": 0.3,
    "missing": 0.0,
}
Level = Literal["used", "listed", "certified", "learning"]
DOMAIN_CREDIT = {"pratiqué": 1.0, "déclaré": 0.5, "absent": 0.0}
RANK: dict[Level, int] = {"used": 4, "listed": 3, "certified": 2, "learning": 1}
# Too ambiguous to find in free text ('C', 'R', 'Go', 'agents'): only from tool lists.
TEXT_SCAN_EXCLUDED = {"C", "R", "Go", "agents", "REST", "SOC", "Express", "réseaux", "S3"}
AFTER_APOSTROPHE = {"ai"}  # French "j'ai" is never Artificial Intelligence


def _text_pattern(spelling: str) -> re.Pattern[str]:
    before = r"(?<![\w'’])" if spelling in AFTER_APOSTROPHE else r"(?<!\w)"
    return re.compile(rf"{before}{re.escape(spelling)}(?!\w)")


TEXT_PATTERNS = [
    (_text_pattern(spelling), name)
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
        # A skill group named after a known field ('Artificial Intelligence: ML, DL...',
        # 'AI Frameworks: PyTorch...') declares that field too.
        category = canonical(skill.category or "")
        if category and domain_of(category):
            group = f"rubrique « {skill.category} »"
            add(category, level, CvEvidence(ref=f"skills.{position}", label=group))
    for position, cert in enumerate(profile.certifications):
        # Light proof, never cumulated: the strongest level of a skill wins (RANK).
        text = norm(cert.name)
        label = f"certification « {cert.name} »" + (f" ({cert.issuer})" if cert.issuer else "")
        for name in {name for pattern, name in TEXT_PATTERNS if pattern.search(text)}:
            add(name, "certified", CvEvidence(ref=f"certifications.{position}", label=label))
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
    members = concept_members(name)
    if (concept or members) and status not in {"used"}:
        # 'Deep Learning' asked: PyTorch used in a project proves practice of the field;
        # 'AI frameworks' asked: PyTorch used proves one of the frameworks.
        in_field = [
            p
            for p in cv.values()
            if p.name != name
            and (p.name in members or (concept and concept in _domains_of(p.name)))
        ]
        used = [p for p in in_field if p.level == "used"]
        if used:
            status, via = "via_domain", [p.name for p in used[:4]]
            evidence = [e for p in used[:2] for e in p.evidence[:1]]
        elif members and status == "missing":
            # 'AI frameworks' asked, PyTorch only declared: one framework is declared.
            listed = [p for p in in_field if p.level == "listed"]
            if listed:
                status, via = "listed", [p.name for p in listed[:4]]
                evidence = [e for p in listed[:2] for e in p.evidence[:1]]
    if status == "missing":
        for other in substitutes(name):
            substitute = cv.get(norm(other))
            if substitute is not None and substitute.level in {"used", "listed"}:
                status, via, evidence = "transferable", [substitute.name], substitute.evidence[:2]
                break
    close: Literal["same", "near"] | None = None
    target = domain_of(name)
    if status == "missing" and target and not concept and not members:
        # Tool Z asked, never used, but X and Y practised in its field (or a close one).
        ranked: dict[str, list[Practice]] = {"same": [], "near": []}
        for p in cv.values():
            field = domain_of(p.name)
            if p.level != "used" or not field:
                continue
            closeness = proximity(target, field)
            if closeness is not None:
                ranked[closeness].append(p)
        for group in ranked.values():
            # Tools first (family tools, then others); a practised field ('Deep Learning')
            # is a base only when no tool is.
            group.sort(key=lambda p: (p.name in CONCEPTS, p.name not in FAMILY_MEMBERS))
        for rank in ("same", "near"):
            if ranked[rank]:
                close = "same" if rank == "same" else "near"
                status, via = "adaptable", [p.name for p in ranked[rank][:3]]
                evidence = [e for p in ranked[rank][:2] for e in p.evidence[:1]]
                break
    evidence = list({e.ref: e for e in evidence}.values())  # one project cited once
    coverage = COVERAGE[status]
    if status == "transferable" and cv[norm(via[0])].level == "listed":
        coverage = TRANSFERABLE_LISTED
    if status == "adaptable" and close == "near":
        coverage = ADAPTABLE_NEAR
    return RequirementMatch(
        name=requirement.name,
        canonical=name,
        strength=requirement.strength,
        domain=concept or domain_of(name),
        status=status,
        proximity=close,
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


def _tip(item: RequirementMatch) -> AdaptationTip:
    """Concrete, honest actions: build on what is practised, never claim the tool."""
    skill, base = item.canonical, item.via
    project = item.evidence[0].label if item.evidence else None
    topics = DOMAIN_TOPICS.get(item.domain or "")
    actions: list[str] = []
    if base and project and item.proximity == "near":
        actions.append(
            f"Mini-projet (1 à 2 semaines) : ajoutez {skill} à {project}, où vous avez "
            f"pratiqué {base[0]} ; publiez-le (GitHub) et ajoutez-le au CV."
        )
    elif base and project:
        actions.append(
            f"Mini-projet (1 à 2 semaines) : refaites {project} avec {skill} à la place de "
            f"{base[0]}, publiez-le (GitHub) et ajoutez-le au CV."
        )
    else:
        actions.append(
            f"Mini-projet démontrable avec {skill} (tutoriel officiel puis un cas à vous), "
            "publié sur GitHub et ajouté au CV."
        )
    if topics:
        actions.append(f"Révisez {skill} sous l'angle de {item.domain} : {topics}.")
    if base:
        actions.append(
            f"En lettre ou en entretien : dites que vous avez pratiqué {', '.join(base)} et ce "
            f"qui change avec {skill} ; n'écrivez pas {skill} comme compétence avant de l'avoir "
            "utilisé."
        )
    return AdaptationTip(
        skill=skill,
        strength=item.strength,
        status=item.status,
        domain=item.domain,
        base=base,
        base_project=project,
        actions=actions,
    )


def adaptation(assessed: list[RequirementMatch]) -> Adaptation:
    gaps = [
        r
        for r in assessed
        if r.kind == "technology" and r.status in {"missing", "adaptable", "transferable"}
    ]
    if not gaps:
        return Adaptation()
    credit = [
        1.0 if r.status == "transferable" else ADAPT_CREDIT.get(r.proximity or "", 0.0)
        for r in gaps
    ]
    total = sum(r.weight for r in gaps)
    score = sum(r.weight * c for r, c in zip(gaps, credit, strict=True)) / total if total else 0
    order = {"mandatory": 0, "optional": 1, "mentioned": 2}
    tips = [_tip(r) for r in sorted(gaps, key=lambda r: (order[r.strength], -r.coverage))]
    return Adaptation(
        score=round(100 * score),
        gaps=len(gaps),
        adaptable=sum(r.status in {"adaptable", "transferable"} for r in gaps),
        tips=tips[:6],
    )


def main_domain(offer: OfferProfile, assessed: list[RequirementMatch]) -> str | None:
    """The field of the offer's project, not of its longest list.

    Every requirement adds its weight to its domain AND to the parents of that domain
    (LangChain -> IA générative -> NLP -> Machine Learning -> Intelligence artificielle);
    a field or tool named in the title adds a mandatory weight. Observed: an 'AI Engineer'
    offer whose skill list named 'Privacy' and 'Security' got Cybersécurité as its main
    domain when only the largest single domain was taken."""
    weights: dict[str, float] = {}
    for item in assessed:
        for domain in lineage(item.domain) if item.domain else []:
            weights[domain] = weights.get(domain, 0.0) + WEIGHT[item.strength]
    title = norm(offer.title or "")
    for name in {name for pattern, name in TEXT_PATTERNS if pattern.search(title)}:
        field = concept_domain(name) or domain_of(name)
        for domain in lineage(field) if field else []:
            weights[domain] = weights.get(domain, 0.0) + WEIGHT["mandatory"]
    weights.pop("Langages", None)  # a programming language is a tool, not the project's field
    if not weights:
        return None
    # A parent always weighs at least as much as its child: on a tie, the specific field
    # wins (Deep Learning, not Intelligence artificielle, when everything is Deep Learning).
    return max(weights, key=lambda d: (weights[d], len(lineage(d))))


def _found_in_text(item: RequirementMatch, cv: CandidateProfile) -> RequirementMatch:
    """A term outside the taxonomy ('n8n') is in no skill index: look for it, whole word,
    in the entries where the candidate acted, then in the declared skills."""
    pattern = re.compile(rf"(?<![\w+#]){re.escape(norm(item.name))}(?![\w+#])")
    for kind in ("experience", "projects", "associations"):
        for position, entry in enumerate(getattr(cv, kind)):
            text = norm(" ".join([entry.title or "", entry.description or "", *entry.highlights,
                                  *entry.technologies]))  # fmt: skip
            if pattern.search(text):
                evidence = CvEvidence(ref=f"{kind}.{position}", label=_label(entry))
                return item.model_copy(update={"status": "used", "evidence": [evidence]})
    for position, skill in enumerate(cv.skills):
        if pattern.search(norm(skill.name)):
            evidence = CvEvidence(ref=f"skills.{position}", label=f"compétence « {skill.name} »")
            return item.model_copy(update={"status": "listed", "evidence": [evidence]})
    return item


def _bonus(items: list[RequirementMatch]) -> tuple[int, list[str]]:
    """Up to BONUS_MAX points for unscored terms the CV shows (weighted by strength)."""
    total = sum(WEIGHT[i.strength] for i in items)
    if not total:
        return 0, []
    earned = sum(WEIGHT[i.strength] * BONUS_CREDIT.get(i.status, 0.0) for i in items)
    terms = [i.name for i in items if BONUS_CREDIT.get(i.status, 0.0) > 0]
    return round(BONUS_MAX * earned / total), terms


def _one_per_group(items: list[RequirementMatch], offer: OfferProfile) -> list[RequirementMatch]:
    """'React, Angular ou Vue': one requirement, the best covered option kept and the others
    listed as alternatives; never three gaps, never counted three times (ADR-058)."""
    group_of = {(r.name, r.source): r.group for r in offer.requirements if r.group is not None}
    groups: dict[str, list[RequirementMatch]] = {}
    for item in items:
        group = group_of.get((item.name, item.offer_source))
        if group is not None:
            groups.setdefault(group, []).append(item)
    dropped: set[int] = set()
    for members in groups.values():
        if len(members) < 2:
            continue
        rank = {"mandatory": 2, "optional": 1, "mentioned": 0}
        best = max(members, key=lambda r: (r.coverage, r.kind != "unknown"))
        strongest = max(members, key=lambda r: rank[r.strength]).strength
        best.strength = strongest
        best.alternatives = [m.canonical for m in members if m is not best]
        dropped |= {id(m) for m in members if m is not best}
    return [item for item in items if id(item) not in dropped]


def match(offer: OfferProfile, cv: CandidateProfile, today: date | None = None) -> MatchReport:
    practices = index_cv(cv)
    requirements: list[RequirementMatch] = []
    languages: list[LanguageMatch] = []
    soft: list[str] = []
    generic: list[str] = []
    bonus_items: list[RequirementMatch] = []
    for requirement in offer.requirements:
        if requirement.category == "soft_skill":
            soft.append(requirement.name)
        elif requirement.category == "language":
            languages.append(match_language(requirement, cv))
        else:
            kind = "unknown" if requirement.unverified else requirement_kind(requirement.name)
            if kind == "unknown" and requirement.skill_score is not None:
                kind = "technology"  # outside the taxonomy, but the skill judge kept it
            if kind == "generic":
                generic.append(requirement.name)
                continue
            item = match_requirement(requirement, practices)
            item.kind = kind
            if kind == "unknown" and not requirement.unverified:
                if item.status == "missing":
                    item = _found_in_text(item, cv)
                bonus_items.append(item)
            requirements.append(item)
    requirements = _one_per_group(requirements, offer)
    assessed = [r for r in requirements if r.kind != "unknown"]

    # Domains: what the offer is about vs where the candidate has practised.
    offer_domains: dict[str, tuple[float, list[str]]] = {}
    for item in assessed:
        if item.domain:
            weight, names = offer_domains.get(item.domain, (0.0, []))
            offer_domains[item.domain] = (weight + WEIGHT[item.strength], names + [item.canonical])
    practised: dict[str, tuple[str, list[str]]] = {}
    for practice in practices.values():
        for domain in _domains_of(practice.name):
            level, names = practised.get(domain, ("déclaré", []))
            if practice.level == "used":
                level = "pratiqué"
            if practice.level not in {"learning", "certified"}:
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
    main = main_domain(offer, assessed)
    for item in assessed:
        in_main = main is not None and item.domain is not None and main in lineage(item.domain)
        item.weight = WEIGHT[item.strength] * (MAIN_DOMAIN_FACTOR if in_main else 1.0)
    scored = [(r.strength, r.weight, r.coverage) for r in assessed]
    scored += [(lang.strength, WEIGHT[lang.strength], lang.coverage) for lang in languages]
    total = sum(w for _, w, _ in scored)
    requirement_score = sum(w * c for _, w, c in scored) / total if total else 0.0

    def coverage(strength: str) -> Coverage:
        values = [c for s, _, c in scored if s == strength]
        return Coverage(covered=round(sum(values), 2), total=len(values))

    mandatory, optional = coverage("mandatory"), coverage("optional")
    domain_total = sum(d.offer_weight for d in domains)
    alignment = (
        sum(d.offer_weight * DOMAIN_CREDIT[d.candidate] for d in domains) / domain_total
        if domain_total
        else requirement_score
    )
    assessable = bool(assessed)
    blended = (REQUIREMENT_SHARE * requirement_score + DOMAIN_SHARE * alignment) / (
        REQUIREMENT_SHARE + DOMAIN_SHARE
    )
    bonus, bonus_terms = _bonus(bonus_items) if assessable else (0, [])
    score = min(100, round(100 * blended) + bonus) if assessable else 0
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
        assessable=assessable,
        main_domain=main,
        generic_terms=generic,
        requirement_score=round(100 * requirement_score),
        domain_alignment=round(100 * alignment),
        verdict=_verdict(score, mandatory) if assessable else "non_evaluable",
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
        adaptation=adaptation(assessed),
        bonus_points=bonus,
        bonus_terms=bonus_terms,
    )
