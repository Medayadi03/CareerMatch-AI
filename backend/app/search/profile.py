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

User's request (2026-12-12): more compatible offers, from what the projects and experiences
are about and from the presentation.
- summary: every known term (taxonomy tools and fields, their aliases) counted in the titles,
  descriptions, bullets and technologies of the experiences, projects and activities; a term
  repeated across them weighs more ("si les mots se répètent, on est dans le bon chemin");
- intents: terms of the presentation, headline, target role or summary that no experience,
  project or skill shows; they become search keywords and count in the quick ranking.
A word unknown to the taxonomy is not searched: it would bring noise ('motivé', 'rigoureux').
"""

import re
from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints

from app.extraction.grounding import norm
from app.extraction.models import CandidateProfile, Entry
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
MAX_KEYWORDS = 6  # + the latest offers: 7 requests, 1 per second, cached 1 h
SPARE_KEYWORDS = 6  # searched only in place of a keyword that finds too few offers
SUMMARY_TERMS = 15


class FieldInterest(BaseModel):
    field: str
    weight: float = Field(description="Sum of the proofs and intents (relative)")
    skills: list[str] = Field(description="CV skills behind it, strongest first")
    stated: bool = Field(description="Named in the presentation, headline or target role")


class TermCount(BaseModel):
    name: str
    count: int = Field(description="Times written in experiences, projects and activities")
    entries: int = Field(description="Experiences, projects or activities that name it")
    stated: bool = Field(description="Also named in the presentation, headline or target role")


class CvInterests(BaseModel):
    target_role: str | None
    fields: list[FieldInterest]
    skills: list[str] = Field(description="Practised skills first, then listed ones")
    keywords: list[str] = Field(description="What the agent searches on the source")
    summary: list[TermCount] = Field(
        default_factory=list, description="What the experiences and projects are about"
    )
    intents: list[str] = Field(
        default_factory=list,
        description="Named in the presentation only: wanted, not shown elsewhere in the CV",
    )
    spares: list[str] = Field(
        default_factory=list,
        description="Next keywords from the CV, searched when one finds too few offers",
    )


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


def _entry_text(entry: Entry) -> str:
    parts = [entry.title, entry.description, *entry.highlights, *entry.technologies]
    return norm(" ".join(p for p in parts if p))


def _summary(profile: CandidateProfile, stated: set[str]) -> list[TermCount]:
    """Known terms of the experiences, projects and activities, most repeated first."""
    counts: dict[str, list[int]] = {}
    for entry in [*profile.experience, *profile.projects, *profile.associations]:
        text = _entry_text(entry)
        seen: dict[str, int] = {}
        for pattern, name in TEXT_PATTERNS:
            found = len(pattern.findall(text))
            if found:
                seen[name] = seen.get(name, 0) + found
        for name, found in seen.items():
            total = counts.setdefault(name, [0, 0])
            total[0] += found
            total[1] += 1
    ranked = sorted(counts.items(), key=lambda item: (-item[1][1], -item[1][0], item[0]))
    return [
        TermCount(name=name, count=count, entries=entries, stated=name in stated)
        for name, (count, entries) in ranked
    ]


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
    stated = _stated_names(profile)
    summary = _summary(profile, stated)
    shown = {t.name for t in summary} | {name for _, name in skills}
    intents = sorted(name for name in stated if name not in shown)
    for term in summary:  # repeated across experiences and projects: a stronger field
        for field in _fields(term.name)[:1]:
            weights[field] = weights.get(field, 0.0) + 0.25 * (term.entries - 1)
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
    words, spares = _keywords(profile.identity.target_role, fields, summary, top_skills, intents)
    return CvInterests(
        target_role=profile.identity.target_role,
        fields=fields,
        skills=top_skills[:12],
        keywords=words,
        spares=spares,
        summary=summary[:SUMMARY_TERMS],
        intents=intents,
    )


def _search_word(name: str) -> str:
    field = concept_domain(name)
    return SEARCH_WORD.get(field, name) if field and field == name else name


def _keywords(
    target: str | None,
    fields: list[FieldInterest],
    summary: list[TermCount],
    skills: list[str],
    intents: list[str],
) -> tuple[list[str], list[str]]:
    """Target role, the 3 main fields, the tools most repeated across the experiences and
    projects (then the strongest skills), and what the presentation alone asks for. The
    first MAX_KEYWORDS are searched; the next ones (other fields, tools, intents) are the
    spares, searched in place of a keyword that finds too few offers (2026-12-12: one
    keyword found 1 offer on pfebooks.com)."""
    words: list[str] = []
    if target and len(re.findall(r"\w+", target)) <= 3:
        words.append(target)  # a short role ('Data scientist'); long ones match nothing
    words += [SEARCH_WORD[f.field] for f in fields[:3] if f.field in SEARCH_WORD]
    tools = [t.name for t in summary if not concept_domain(t.name)]
    tools += [name for name in skills if not concept_domain(name) and name not in tools]
    words += tools[:2]
    words += [_search_word(name) for name in intents][:2]
    spares = [SEARCH_WORD[f.field] for f in fields[3:6] if f.field in SEARCH_WORD]
    spares += tools[2:6] + [_search_word(name) for name in intents][2:4]
    unique: list[str] = []
    for word in [*words, *spares]:
        if norm(word) not in {norm(w) for w in unique}:
            unique.append(word)
    head = [w for w in unique if w in words][:MAX_KEYWORDS]
    return head, [w for w in unique if w not in head][:SPARE_KEYWORDS]


Keyword = Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=40)]
MAX_CHOSEN = 8  # + the latest offers: 9 requests at most, 1 per second, cached 1 h


class KeywordChoice(BaseModel):
    """The candidate's edits of the spontaneous search keywords (user's request 2026-12-12),
    kept under the account: they still apply to the next CV version."""

    added: list[Keyword] = Field(default_factory=list, max_length=MAX_CHOSEN)
    removed: list[Keyword] = Field(default_factory=list, max_length=40)


def apply_choice(keywords: list[str], choice: KeywordChoice | None) -> list[str]:
    """The CV's keywords minus the removed ones, plus the added ones (8 at most)."""
    if choice is None:
        return keywords
    removed = {norm(word) for word in choice.removed}
    words = [w for w in keywords if norm(w) not in removed]
    for word in choice.added:
        if norm(word) not in {norm(w) for w in words}:
            words.append(word)
    return words[:MAX_CHOSEN]


class CvChange(BaseModel):
    """What changed for the search between the previous CV of the account and the new one.

    User's request (2026-12-12): a new CV version must update the search, with a new search
    only when the change is large. Deterministic, from what the agent reads (read_cv): no
    identity, no contact, no CV text. A heuristic, written in `reasons`.
    """

    cv_id: str = Field(description="The new CV this change describes")
    first: bool = Field(description="No previous CV in the account")
    major: bool = Field(description="True: a new search; false: same offers, scores redone")
    reasons: list[str]
    added_skills: list[str] = Field(default_factory=list)
    removed_skills: list[str] = Field(default_factory=list)
    added_fields: list[str] = Field(default_factory=list)
    removed_fields: list[str] = Field(default_factory=list)
    keywords: list[str] = Field(default_factory=list, description="Search keywords of the new CV")
    at: int = Field(default=0, ge=0, description="Milliseconds since epoch, set by the server")


MAJOR_SKILL_SHARE = 0.3  # skills added or removed / all skills of both versions
TOP_FIELDS = 3


def compare(old: CvInterests | None, new: CvInterests, cv_id: str) -> CvChange:
    """Large change: the agent would search other keywords, the target role or the main
    fields changed, or at least 30 % of the skills were added or removed."""
    if old is None:
        return CvChange(
            cv_id=cv_id, first=True, major=True, reasons=["premier CV du compte"],
            keywords=new.keywords,
        )  # fmt: skip
    before, after = set(old.skills), set(new.skills)
    added = [s for s in new.skills if s not in before]
    removed = [s for s in old.skills if s not in after]
    old_fields = {f.field for f in old.fields}
    new_fields = {f.field for f in new.fields}
    reasons = []
    if set(old.keywords) != set(new.keywords):
        reasons.append(
            "mots-clés de recherche différents : " + (", ".join(new.keywords) or "aucun")
        )
    if norm(old.target_role or "") != norm(new.target_role or ""):
        reasons.append(f"poste visé : {new.target_role or 'non indiqué'}")
    if {f.field for f in old.fields[:TOP_FIELDS]} != {f.field for f in new.fields[:TOP_FIELDS]}:
        reasons.append(
            "domaines principaux : " + ", ".join(f.field for f in new.fields[:TOP_FIELDS])
        )
    union = before | after
    share = (len(added) + len(removed)) / len(union) if union else 0.0
    if share >= MAJOR_SKILL_SHARE:
        reasons.append(f"{round(share * 100)} % des compétences ajoutées ou retirées")
    return CvChange(
        cv_id=cv_id,
        first=False,
        major=bool(reasons),
        reasons=reasons or ["mêmes domaines et mêmes mots-clés de recherche"],
        added_skills=added,
        removed_skills=removed,
        added_fields=sorted(new_fields - old_fields),
        removed_fields=sorted(old_fields - new_fields),
        keywords=new.keywords,
    )
