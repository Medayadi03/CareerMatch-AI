"""What the search agent understands of the CV, deterministically (0 LLM token).

User's request (2026-12-09): search from the whole CV, not one skill: the fields worked in
(experiences, projects, listed skills), the presentation and the target role.

- every CV skill with its strongest proof (index_cv): practised 1, certified 0.6, listed
  0.5, learning 0.25, slightly more when several entries prove it;
- each skill credits its field in the taxonomy (full weight) and the parent fields (half);
- the presentation, headline and target role say what the candidate wants: the skills and
  fields they name count as intent (+1 to the field), even without a project behind;
- the generic 'Langages' field and the root 'Intelligence artificielle' (when a more
  precise AI field is present) are not interests.
Output: the ranked fields and skills, and the few source keywords the agent searches.
Interest is not mastery: only the matching of each offer compares proofs.
"""

import re

from pydantic import BaseModel, Field

from app.extraction.grounding import norm
from app.extraction.models import CandidateProfile
from app.matching.matcher import TEXT_PATTERNS, index_cv
from app.matching.taxonomy import ROOT, concept_domain, domain_of, lineage

LEVEL_WEIGHT = {"used": 1.0, "certified": 0.6, "listed": 0.5, "learning": 0.25}
INTENT_WEIGHT = 1.0
NOT_INTERESTS = {"Langages"}
# A short wording the source's full-text search finds, for each field.
SEARCH_WORD = {
    "Intelligence artificielle": "IA",
    "IA générative & LLM": "LLM",
    "Recherche & bases vectorielles": "RAG",
    "Machine Learning": "Machine Learning",
    "Deep Learning": "Deep Learning",
    "NLP": "NLP",
    "Vision par ordinateur": "Computer Vision",
    "MLOps": "MLOps",
    "Data engineering": "Data engineering",
    "Analyse de données & BI": "Data analyst",
    "Bases de données": "SQL",
    "Backend": "Backend",
    "Frontend": "Frontend",
    "DevOps & Cloud": "DevOps",
    "Cybersécurité": "Cybersécurité",
    "Qualité & tests": "Test",
}
MAX_KEYWORDS = 4  # + the latest offers: 5 requests at most, 1 per second


class FieldInterest(BaseModel):
    field: str
    weight: float = Field(description="Sum of the proofs and intents (relative)")
    skills: list[str] = Field(description="CV skills behind it, strongest first")
    stated: bool = Field(description="Named in the presentation, headline or target role")


class CvInterests(BaseModel):
    target_role: str | None
    fields: list[FieldInterest]
    skills: list[str] = Field(description="Practised skills first, then listed ones")
    keywords: list[str] = Field(description="What the agent searches on the source")


def _stated_names(profile: CandidateProfile) -> set[str]:
    identity = profile.identity
    text = norm(
        " ".join(
            t
            for t in (
                identity.presentation,
                identity.headline,
                identity.target_role,
                *profile.summary,
            )
            if t
        )
    )
    return {name for pattern, name in TEXT_PATTERNS if pattern.search(text)}


def _fields(name: str) -> list[str]:
    field = concept_domain(name) or domain_of(name)
    return [f for f in lineage(field) if f not in NOT_INTERESTS] if field else []


def read_cv(profile: CandidateProfile) -> CvInterests:
    weights: dict[str, float] = {}
    behind: dict[str, list[tuple[float, str]]] = {}
    stated_fields: set[str] = set()
    skills: list[tuple[float, str]] = []
    for practice in index_cv(profile).values():
        weight = LEVEL_WEIGHT[practice.level] * min(1.5, 1 + 0.25 * (len(practice.evidence) - 1))
        skills.append((weight, practice.name))
        for depth, field in enumerate(_fields(practice.name)):
            share = weight if depth == 0 else weight / 2
            weights[field] = weights.get(field, 0.0) + share
            behind.setdefault(field, []).append((share, practice.name))
    for name in _stated_names(profile):
        for field in _fields(name)[:1]:
            weights[field] = weights.get(field, 0.0) + INTENT_WEIGHT
            stated_fields.add(field)
    precise_ai = any(f != ROOT and ROOT in lineage(f) for f in weights)
    if precise_ai and ROOT not in stated_fields:
        weights.pop(ROOT, None)  # 'IA' only adds noise next to 'NLP' or 'LLM'
    ranked = sorted(weights.items(), key=lambda item: -item[1])
    fields = [
        FieldInterest(
            field=field,
            weight=round(weight, 2),
            skills=[name for _, name in sorted(behind.get(field, []), key=lambda i: -i[0])][:6],
            stated=field in stated_fields,
        )
        for field, weight in ranked
        if weight >= 0.5
    ]
    top_skills = [name for _, name in sorted(skills, key=lambda item: -item[0])]
    return CvInterests(
        target_role=profile.identity.target_role,
        fields=fields,
        skills=top_skills[:12],
        keywords=_keywords(profile.identity.target_role, fields, top_skills),
    )


def _keywords(target: str | None, fields: list[FieldInterest], skills: list[str]) -> list[str]:
    words: list[str] = []
    if target and len(re.findall(r"\w+", target)) <= 3:
        words.append(target)  # a short role ('Data scientist'); long ones match nothing
    words += [SEARCH_WORD[f.field] for f in fields[:2] if f.field in SEARCH_WORD]
    words += [name for name in skills if not concept_domain(name)][:2]  # tools, not fields
    unique: list[str] = []
    for word in words:
        if norm(word) not in {norm(w) for w in unique}:
            unique.append(word)
    return unique[:MAX_KEYWORDS]
