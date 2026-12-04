"""Senior-recruiter signals, computed by code from the CV result and the ATS report. 0 token.

MATCHING_SPEC §3.3: what a senior technical recruiter checks after the ATS screen, kept as
deterministic signals so the LLM only explains them:
- relevance: which offer skills each experience/project demonstrates (from the ATS evidence,
  never re-matched);
- contribution: an action verb ('conçu', 'développé', 'j'ai', 'built');
- depth: deployment, tests, CI/CD, evaluation;
- results: figures tied to an effect (%, ms, users, F1...);
- coherence: technical skills listed but never used in an experience or project;
- verifiable links: GitHub, portfolio, LinkedIn.
A missing signal is "not written", never "not done" (AGENTS.md).
"""

import re

from app.ats.keywords import PRACTICE, CvItem, cv_items, normalized_match
from app.ats.models import AtsReport
from app.extraction.grounding import norm
from app.extraction.models import CandidateProfile
from app.matching.models import EntrySignal, MatchReport, SeniorSignals
from app.matching.taxonomy import LANGUAGES, normalize_skill
from app.offers.entities import is_known
from app.offers.models import Requirement

# Past participle, infinitive or first person: the candidate did it. A noun ('Développement
# d'un chatbot') describes the project, not the person's part in it.
CONTRIBUTION = re.compile(
    r"\b(?:j'ai|conc(?:u|ue|us|evoir)|develop(?:pe|pee|per|ped)|implement(?:e|ee|er|ed)|"
    r"realis(?:e|ee|er)|construi(?:t|te|re)|mis en place|mettre en place|"
    r"deploy(?:e|ee|er|ed)|automatis(?:e|ee|er)|optimis(?:e|ee|er)|entrain(?:e|ee|er)|"
    r"integr(?:e|ee|er|ated)|cre(?:e|ee|er|ated)|built|designed|led|trained|architectur(?:e|ed))\b"
)
DEPTH = {
    "déploiement": re.compile(r"\bdeploi\w*|\bdeploy\w*|\bmise en production|\bin production"),
    "tests": re.compile(r"\btests?\b|\bpytest\b|\bjunit\b|\bunit test"),
    "CI/CD": re.compile(
        r"\bci/cd\b|\bgithub actions\b|\bgitlab ci\b|\bjenkins\b|integration continue"
    ),
    "évaluation": re.compile(r"\bevalu\w*|\bbenchmark\w*|\bmetriques?\b|\bmetrics?\b"),
}
METRIC = re.compile(
    r"\d+(?:[.,]\d+)?\s?(?:%|ms\b|×|x\b|k\b)"
    r"|\d+(?:[.,]\d+)?\s(?:utilisateurs|users|clients|requêtes|requests|images|documents)\b"
    r"|\b(?:F1|accuracy|précision|precision|rappel|recall|AUC)\W{0,3}\d+(?:[.,]\d+)?",
    re.IGNORECASE,
)
TEAM = re.compile(r"\b(?:en (?:equipe|binome)(?: de \d+)?|team of \d+|in a team)\b")
SECTION = {"expérience": "expérience", "projets": "projet", "associations": "association"}


def _entry_signal(item: CvItem, requirements: list[str]) -> EntrySignal:
    text = norm(item.text)
    verb = CONTRIBUTION.search(text)
    team = TEAM.search(text)
    return EntrySignal(
        ref=item.ref,
        section=SECTION[item.section],
        label=item.label or item.ref,
        requirements=requirements,
        contribution=verb.group() if verb else None,
        depth=[name for name, pattern in DEPTH.items() if pattern.search(text)],
        metrics=list(dict.fromkeys(m.group().strip() for m in METRIC.finditer(item.text)))[:3],
        team=team.group() if team else None,
        line_ids=list(item.line_ids),
    )


def _probe(name: str) -> Requirement:
    return Requirement(
        name=name, category="technical", strength="mentioned", reason="cv_skill",
        source=name, evidence=["cv"],
    )  # fmt: skip


def unused_skills(profile: CandidateProfile, practice: list[CvItem]) -> list[str]:
    """Technical skills of the skills section that no experience/project/association names.
    Soft skills and languages are left out: a project text cannot show them."""
    unused: list[str] = []
    for skill in profile.skills:
        name = normalize_skill(skill.name)
        if norm(name) in LANGUAGES or name in LANGUAGES.values() or not is_known(name):
            continue
        if not normalized_match(_probe(skill.name), practice).found and name not in unused:
            unused.append(name)
    return unused


def disagreements(report: MatchReport, ats: AtsReport) -> list[str]:
    """The matcher says practised and the ATS found nothing, or the reverse. Shown to the
    user and in the details; never resolved silently."""
    found = {norm(k.normalized): k for k in ats.keywords or []}
    issues: list[str] = []
    for item in report.requirements:
        keyword = found.get(norm(normalize_skill(item.name))) or found.get(norm(item.canonical))
        if keyword is None:
            continue
        if item.status == "used" and not keyword.normalized_match.found:
            issues.append(f"{item.canonical} : pratiqué selon le matching, non trouvé par l'ATS")
        elif item.status in {"missing", "transferable"} and keyword.normalized_match.found:
            issues.append(f"{item.canonical} : trouvé par l'ATS, absent selon le matching")
    return issues


def senior_signals(profile: CandidateProfile, ats: AtsReport, report: MatchReport) -> SeniorSignals:
    items = cv_items(profile)
    practice = [item for item in items if item.section in PRACTICE]
    per_entry: dict[str, list[str]] = {}
    for keyword in ats.keywords or []:
        for evidence in keyword.normalized_match.evidence:
            if evidence.section in PRACTICE and keyword.normalized not in per_entry.get(
                evidence.item, []
            ):
                per_entry.setdefault(evidence.item, []).append(keyword.normalized)
    entries = [_entry_signal(item, per_entry.get(item.ref, [])) for item in practice]
    identity = profile.identity
    links = [
        label
        for label, value in (
            ("GitHub", identity.github),
            ("portfolio", identity.portfolio),
            ("LinkedIn", identity.linkedin),
        )
        if value
    ]
    return SeniorSignals(
        entries=entries,
        unused_skills=unused_skills(profile, practice),
        wording=[
            f"{k.normalized_match.cv_form} (offre : {k.term})"
            for k in ats.keywords or []
            if k.status == "trouve_normalise" and k.normalized_match.cv_form
        ],
        links=links,
        disagreements=disagreements(report, ats),
    )
