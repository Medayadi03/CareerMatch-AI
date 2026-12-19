"""Domains of a subject and its quick ranking against the CV. Deterministic, 0 token.

- Domains: the taxonomy fields of the known terms the subject names, the most named first
  ('Vision par ordinateur' before the root 'Intelligence artificielle'). Shown for every
  subject, also those far from the CV, so the candidate sees what the document offers.
- Quick ranking: the search pre-filter (app/search/prefilter.py) on the subject's text: CV
  skills and fields named. It decides which subjects are analysed first; the percentage
  itself is always the « CV × Offre » matching on the verified extraction.
"""

import re
from collections import Counter

from app.extraction.grounding import norm
from app.extraction.models import CandidateProfile
from app.matching.matcher import TEXT_PATTERNS
from app.matching.taxonomy import DOMAINS, ROOT, concept_domain, domain_of
from app.search.models import SourceOffer
from app.search.prefilter import prefilter
from app.search.profile import NOT_INTERESTS, read_cv

MAX_DOMAINS = 3
MAX_TECHNOLOGIES = 10
# French phrases that contain a tool's name without naming the tool (measured 2026-12-17 on
# a synthetic catalogue: 'Tableau de bord' was read as the BI tool Tableau).
NOT_THE_TOOL = {
    "Tableau": re.compile(r"\btableaux? de bord\b"),
    # 'en vue de', 'point de vue', 'une vue d'ensemble': the French word, not Vue.js
    "Vue.js": re.compile(
        r"\b(?:en|point de|une|la|les|de|sa|cette|a) vues?\b(?!\.?js)|\bvues? d.ensemble\b"
    ),
}


def known_terms(text: str) -> list[str]:
    """Taxonomy names written in the text, the most repeated first."""
    value = norm(text)
    counts: Counter[str] = Counter()
    for pattern, name in TEXT_PATTERNS:
        found = len(pattern.findall(value))
        if name in NOT_THE_TOOL:
            found -= len(NOT_THE_TOOL[name].findall(value))
        if found > 0:
            counts[name] += found
    return [name for name, _ in counts.most_common()]


def domains(names: list[str]) -> list[str]:
    counts: Counter[str] = Counter()
    for name in names:
        field = name if name in DOMAINS else concept_domain(name) or domain_of(name)
        if field and field not in NOT_INTERESTS:
            counts[field] += 1
    ranked = sorted(counts.items(), key=lambda item: (-item[1], item[0] == ROOT, item[0]))
    return [name for name, _ in ranked][:MAX_DOMAINS]


def technologies(names: list[str]) -> list[str]:
    return [name for name in names if domain_of(name) is not None][:MAX_TECHNOLOGIES]


def quick_scores(
    offers: list[SourceOffer], cv: CandidateProfile
) -> dict[str, tuple[float, list[str]]]:
    """Pre-filter score and CV skills named, by offer URL."""
    interests = read_cv(cv)
    ranked = prefilter(offers, "", cv, interests.fields, interests.intents)
    return {item.offer.url: (item.score, item.cv_skills) for item in ranked}
