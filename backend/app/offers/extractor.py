"""Offer extraction: deterministic sections -> one LLM call per section -> verification.

Calls: one 'header' call (title, company, place, contract, experience, degree) and one
'requirements' call per section that can hold requirements. Company presentation,
benefits and practical-information sections cost 0 requirement tokens.
"""

import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from dataclasses import field as dataclass_field
from time import perf_counter

from pydantic import BaseModel

from app.documents.layout import LayoutLine
from app.documents.reading import DocumentReading, read
from app.documents.structured import EXTENDED_CANONICAL, EXTENDED_PATTERN
from app.extraction.grounding import find_lines, is_common_word_use, norm
from app.llm.gateway import LlmGateway
from app.llm.routing import CascadeRouter
from app.llm.types import CallRecord
from app.matching.taxonomy import ALIASES, LANGUAGES, requirement_kind
from app.offers.entities import (
    classify,
    constraint_text,
    is_constraint,
    is_degree_field,
    is_known,
    is_qualification,
    normalized_name,
)
from app.offers.learned import is_not_skill, skill_patterns
from app.offers.models import (
    OfferCall,
    OfferExtraction,
    OfferHeaderDraft,
    OfferProfile,
    OfferRejection,
    OfferReview,
    OfferSection,
    OfferTotals,
    Requirement,
    RequirementsDraft,
    Strength,
)
from app.offers.nlp import is_french, named_entities, opens_on_infinitive, shared, term_role
from app.offers.prompts import LIST_SEPARATOR, PROMPT_VERSION, build_messages, output_budget
from app.offers.review import review as review_offer
from app.offers.roles import RoleReading, read_roles
from app.offers.sections import (
    DEFAULT_STRENGTH,
    Section,
    heading_kind,
    inline_kind,
    label_parts,
    segment,
    strength_of,
)
from app.offers.version import extraction_version

NO_REQUIREMENTS = {"company", "benefits", "conditions", "deliverables"}
# Title and contract sit at the top; degree and experience are usually in 'Profil'.
HEADER_SOURCES = {"header", "conditions", "other", "requirements"}
REQUIREMENT_KINDS = {"requirements", "preferred", "responsibilities"}
SKILL_KINDS = {"requirements", "preferred", "stack"}
# Not skills: durations, dates, salaries ('6 mois', 'février 2027', '1200 DT').
NOT_A_SKILL = re.compile(r"\d")
# A contact is never a skill, whoever proposed it ('contact.x@mail.com' read as 'missing').
CONTACT = re.compile(r"@|https?://|www\.|\.(?:com|org|net|tn|fr)\b|\+?\d[\d .-]{7,}\d")
RANK: dict[Strength, int] = {"mandatory": 3, "optional": 2, "mentioned": 1}
LANGUAGE_NAMES = set(LANGUAGES.values())
MULTIWORD_ALIASES = [(norm(a), t) for a, t in ALIASES.items() if " " in a and len(a) >= 8]

SPOKEN = {
    "francais", "anglais", "arabe", "allemand", "espagnol", "italien", "chinois", "japonais",
    "english", "french", "arabic", "german", "spanish", "italian", "chinese", "japanese",
}  # fmt: skip
LEVEL = re.compile(
    r"\b(?:courant|bilingue|natif|native|fluent|professionnel|professional|intermediaire|"
    r"intermediate|notions|basic|lu,? ecrit,? parle|[abc][12])\b"
)
# '2 ans', '3+ years', '2 à 3 ans' (minimum = first number).
YEARS = re.compile(r"(\d+)\s*\+?\s*(?:(?:a|-|to)\s*\d+\s*)?(?:ans?|annees?|years?)\b")
EXPERIENCE_LINE = re.compile(r"\d+\s*\+?\s*(?:ans?|annees?|years?)[^.;\n]{0,25}experience")
# On normalized text: 'Bac+5', 'Master', 'diplôme d'ingénieur', 'Bachelor's degree'...
DEGREE_LINE = re.compile(
    r"\b(?:bac\s*\+\s*\d|master|licence|bachelor|mastere|doctorat|phd|"
    r"diplome|degree|ecole d'ingenieur|cycle ingenieur|engineering school|"
    r"etudiante?s? (?:en|d'|de)|eleve ingenieur|students? (?:in|of))"
)
_LEADING_BULLET = re.compile(r"^\s*(?:[•·▪●◦*>✓✔➢➤→-]|\d+[.)])\s+")


def _years(text: str | None) -> int | None:
    match = YEARS.search(norm(text)) if text else None
    return int(match.group(1)) if match else None


# Items one requirements call may return. A PwC offer listed 61 tools in 3 lines: one call
# needed 1 672 output tokens, beyond the budget and the 60 s timeout, so the whole section
# was lost on every search (measured 2026-12-11). Smaller calls stay fast and are cached.
MAX_ITEMS_PER_CALL = 24


def _parts(section: Section) -> list[Section]:
    """A dense section split into groups of whole lines, each one call. Every item is
    still verified against its own line, under the same heading."""
    groups: list[list[LayoutLine]] = []
    current: list[LayoutLine] = []
    items = 0
    for line in section.lines:
        count = 1 + len(LIST_SEPARATOR.findall(line.text))
        if current and items + count > MAX_ITEMS_PER_CALL:
            groups.append(current)
            current, items = [], 0
        current.append(line)
        items += count
    if current:
        groups.append(current)
    return [replace(section, lines=group) for group in groups] if len(groups) > 1 else [section]


def _call(
    router: CascadeRouter, task: str, lines: list[LayoutLine], heading: str | None
) -> tuple[BaseModel | None, list[CallRecord]]:
    output: type[BaseModel] = OfferHeaderDraft if task == "header" else RequirementsDraft
    draft, records, _ = router.structured(
        task=f"offer_{task}",
        prompt_version=PROMPT_VERSION,
        messages=build_messages(task, lines, heading),
        output=output,
        max_tokens=output_budget(
            task,
            len(lines),
            sum(len(line.text) for line in lines),
            sum(len(LIST_SEPARATOR.findall(line.text)) for line in lines),
        ),
        cv_free=True,  # the offer's text only: cached 24 h (public offers, never on disk)
    )
    return draft, records


def _skill_lines(sections: list[Section]) -> set[str]:
    """'- Dart', '- Développement mobile' of a skills section, normalized, bullet aside."""
    return {
        norm(_LEADING_BULLET.sub("", line.text))
        for section in sections
        if section.kind in {"requirements", "preferred"}
        for line in section.lines
    }


def _title_from_layout(
    profile: OfferProfile,
    document: DocumentReading,
    rejections: list[OfferRejection],
    skill_lines: set[str] | None = None,
) -> None:
    """A PDF's first line written larger or in bold is its title (role from the shared
    reader). Used when the model gave no title, or gave a technology as title ('Dart' read
    from the profile, offer-pdf-eval-v1): that name is then a skill again (ADR-054)."""
    if not document.lines:
        return
    first = document.lines[0]
    text = first.text.strip()
    if document.roles.get(first.id) != "title" or heading_kind(text) is not None:
        return
    if len(text.split()) < 2 or (profile.company and norm(profile.company) == norm(text)):
        return
    current = profile.title
    a_skill = requirement_kind(current) in {"technology", "domain"} if current else False
    if current and not a_skill and norm(current) not in (skill_lines or set()):
        return
    if current:
        rejections.append(OfferRejection(field="title", value=current, reason="not_the_title"))
    profile.title = text


def _title_not_company(
    profile: OfferProfile, lines: list[LayoutLine], rejections: list[OfferRejection]
) -> None:
    """'Plateforme de suivi des colis' given as the company: the first line of a subject
    sheet is its title. spaCy finds no organisation, person or tool name in it, so it is
    moved to the title (ADR-053). A real name ('Datanova') keeps its place."""
    company = profile.company
    if not company or not lines or norm(company) != norm(lines[0].text):
        return
    if len(company.split()) < 3 or not shared().available or not is_french(company):
        return
    if any(label != "LOC" for _, label in named_entities(company)):
        return
    rejections.append(OfferRejection(field="company", value=company, reason="is_title"))
    profile.company = None
    if not profile.title:
        profile.title = company


def _verify_header(
    draft: OfferHeaderDraft, lines: list[LayoutLine], rejections: list[OfferRejection]
) -> dict[str, str | None]:
    values: dict[str, str | None] = {}
    for field in OfferHeaderDraft.model_fields:
        value = getattr(draft, field)
        if value and norm(value) and find_lines(value, lines):
            values[field] = value.strip()
        else:
            if value and norm(value):
                rejections.append(OfferRejection(field=field, value=value, reason="not_in_source"))
            values[field] = None
    return values


def _labels(line: LayoutLine) -> set[str]:
    label, separator, rest = line.text.partition(":")
    return {norm(label)} if separator and rest.strip() else set()


@dataclass
class Collected:
    """Non-skill entities met while verifying requirements."""

    constraints: list[str] = dataclass_field(default_factory=list)
    qualifications: list[str] = dataclass_field(default_factory=list)


def _written_as_name(name: str, text: str) -> bool:
    """spaCy decides (ADR-053): a name or a tool is kept, a verb or a common noun is not;
    without the model or for English text, the spelling rule below decides."""
    role = term_role(name, text)
    return _named(name, text) if role is None else role == "name"


def _named(name: str, text: str) -> bool:
    """'Flutter' in 'une application avec Flutter': written as a name (capital or digit) and
    not where a sentence starts, where French missions put their verbs ('Collecter',
    'Classer automatiquement'). A tool the taxonomy does not know is kept this way (ADR-052)."""
    body = _LEADING_BULLET.sub("", text).strip()
    match = re.search(rf"(?<![\w-]){re.escape(name.strip())}(?![\w-])", body, re.IGNORECASE)
    if match is None:
        return False
    written = match.group()
    starts = match.start() == 0 or bool(re.search(r"[.!?:;]\s*$", body[: match.start()]))
    return not starts and any(c.isupper() or c.isdigit() for c in written)


def _verify_requirements(
    draft: RequirementsDraft,
    section: Section,
    rejections: list[OfferRejection],
    collected: Collected,
) -> list[Requirement]:
    headings = {norm(section.heading or "")} | {k for line in section.lines for k in _labels(line)}
    result: list[Requirement] = []
    for item in draft.items:
        key = norm(item.name)
        if not key or key in headings or heading_kind(item.name) is not None:
            rejections.append(
                OfferRejection(field="requirement", value=item.name, reason="is_heading")
            )
            continue
        found = [
            i
            for i, line in enumerate(section.lines)
            if find_lines(item.name, [line], whole_word=True)
        ]
        if not found:
            rejections.append(
                OfferRejection(field="requirement", value=item.name, reason="not_in_source")
            )
            continue
        found = [i for i in found if not is_common_word_use(item.name, section.lines[i].text)]
        if not found:  # 'Tableau' read from 'tableau de bord': the word, not the tool
            rejections.append(
                OfferRejection(field="requirement", value=item.name, reason="not_a_skill")
            )
            continue
        # A skill named on several lines ('Python appréciés' and 'Maîtrise de Python'):
        # each line is judged, the strongest statement wins.
        judged = [(strength_of(item.name, section.lines[i], section.kind), i) for i in found]
        stated = [(s, r, i) for (s, r), i in judged if s is not None]
        if stated:
            strength, reason, index = max(stated, key=lambda x: RANK[x[0]])
        else:
            strength = "mentioned" if item.strength == "unspecified" else item.strength
            reason = "model" if item.strength != "unspecified" else "default: no requirement cue"
            index = found[0]
        line = section.lines[index]
        category = "language" if key in SPOKEN else item.category
        if category == "language" and normalized_name(item.name) not in LANGUAGE_NAMES:
            category = "other"  # 'EU' labelled a language by the model (ov05)
        entity = classify(item.name, category)
        if entity == "skill" and category != "language" and _is_constraint_clause(line, item.name):
            # 'EU' taken from 'Eligible to work in the EU': part of a constraint (ov05).
            entity = "constraint"
        if entity == "skill" and all(
            is_degree_field(section.lines[i].text, item.name) for i in found
        ):
            # 'sécurité informatique' from 'Formation Bac+5 en sécurité informatique': the
            # degree's field, part of the qualification (of08).
            entity = "qualification"
        if entity != "skill":
            if entity == "constraint" and section.kind != "responsibilities":
                # A mission is no constraint ('Consulter les salles disponibles', sv07).
                collected.constraints.append(constraint_text(_clause_of(line.text, item.name)))
            elif entity == "qualification":
                collected.qualifications.append(_LEADING_BULLET.sub("", line.text).strip())
            rejections.append(OfferRejection(field="requirement", value=item.name, reason=entity))
            continue
        if (
            section.kind not in {"requirements", "preferred", "stack"}
            and (
                reason in {"model", "default: no requirement cue"}
                or reason.startswith("section:")
                # '🎯 Mission. Concevoir l'interface': a mission label, not a skills label
                or (reason.startswith("label:") and reason[6:].strip() not in SKILL_KINDS)
            )
            and category not in {"language", "certification"}
            and (
                category == "soft_skill"
                or (
                    requirement_kind(item.name) == "unknown"
                    and not _written_as_name(item.name, line.text)
                )
            )
        ):
            # Outside the skills sections, with no cue in the offer, a phrase that is no
            # known technology or field is a noun of the description ('catalogue de
            # services', 'trame de réponse'), not a skill (2026-12-07, user report).
            rejections.append(
                OfferRejection(field="requirement", value=item.name, reason="not_a_skill")
            )
            continue
        if section.kind == "responsibilities" and category not in {"technical", "certification"}:
            # Missions describe tasks: only the tools named there matter ('Présenter',
            # 'tests' observed as 'skills').
            rejections.append(
                OfferRejection(field="requirement", value=item.name, reason="not_a_skill")
            )
            continue
        level = None
        if category == "language":
            after = norm(line.text)[norm(line.text).find(key) :][:40]
            level_match = LEVEL.search(after)
            level = level_match.group() if level_match else None
        normalized = normalized_name(item.name)
        if normalized in LANGUAGE_NAMES:
            category = "language"
        result.append(
            Requirement(
                name=item.name.strip(),
                normalized=normalized,
                category=category,
                strength=strength,
                reason=reason,
                level=level,
                source=line.text.strip(),
                evidence=[line.id] + [section.lines[i].id for i in found if i != index],
            )
        )
    return result


def _lexicon(section: Section, known: set[str]) -> list[Requirement]:
    """Recall safety net: technologies of the shared lexicon the model did not return."""
    added: list[Requirement] = []
    for line in section.lines:
        for match in EXTENDED_PATTERN.finditer(line.text):
            if is_common_word_use(match.group(), line.text):
                continue  # 'tableau de bord' is a dashboard, not the BI tool Tableau
            name = EXTENDED_CANONICAL[match.group().casefold()]
            normalized = normalized_name(name)
            if norm(normalized) in known:
                continue
            known.add(norm(normalized))
            strength, reason = strength_of(match.group(), line, section.kind)
            added.append(
                Requirement(
                    name=name,
                    normalized=normalized,
                    category="technical",
                    strength=strength or "mentioned",
                    reason=f"lexicon; {reason or 'default: no requirement cue'}",
                    source=line.text.strip(),
                    evidence=[line.id],
                )
            )
    return added


STACK_HEADINGS = {
    "technologies", "technologies utilisees", "technologies et outils", "outils et technologies",
    "stack", "stack technique", "tech stack", "technical stack", "environnement technique",
    "technical environment", "outils", "tools",
}  # fmt: skip
_STACK_ITEM = re.compile(r"^[\w][\w.+#/ -]{0,30}$")


def _stack_net(section: Section, known: set[str]) -> list[Requirement]:
    """Third net, for a stack section ('Technologies' / 'n8n, LangGraph, FastAPI'): every
    item of a comma list is a technology the project uses, known to a lexicon or not
    ('n8n' was dropped by the model, 2026-12-07). Short items only, read as written."""
    if norm(section.heading or "") not in STACK_HEADINGS:
        return []
    added: list[Requirement] = []
    for line in section.lines:
        items = [i.strip(" .•") for i in re.split(r"\s*[,;|·]\s*", line.text)]
        if len(items) < 2:
            continue  # a sentence, not a list
        for item in items:
            if not _STACK_ITEM.match(item) or len(item.split()) > 3:
                continue
            normalized = normalized_name(item)
            if norm(normalized) in known or requirement_kind(item) == "generic":
                continue
            known.add(norm(normalized))
            strength, reason = strength_of(item, line, section.kind)
            added.append(
                Requirement(
                    name=item,
                    normalized=normalized,
                    category="technical",
                    strength=strength or DEFAULT_STRENGTH.get(section.kind, "mentioned"),
                    reason=f"stack list; {reason or 'section: ' + section.kind}",
                    source=line.text.strip(),
                    evidence=[line.id],
                )
            )
    return added


def _aliases_net(section: Section, known: set[str]) -> list[Requirement]:
    """Second recall net: multi-word taxonomy wordings ('tests d'intrusion' -> pentest,
    'vision par ordinateur' -> Computer Vision) the model did not return."""
    added: list[Requirement] = []
    for line in section.lines:
        if is_qualification(line.text):
            continue  # 'Formation Bac+5 en sécurité informatique': a degree, not a skill
        text = norm(line.text)
        for alias, target in MULTIWORD_ALIASES:
            if norm(target) in known or not re.search(rf"(?<!\w){re.escape(alias)}(?!\w)", text):
                continue
            known.add(norm(target))
            strength, reason = strength_of(alias, line, section.kind)
            added.append(
                Requirement(
                    name=target,
                    normalized=target,
                    category="technical",
                    strength=strength or "mentioned",
                    reason=f"taxonomy alias '{alias}'; {reason or 'default: no requirement cue'}",
                    source=line.text.strip(),
                    evidence=[line.id],
                )
            )
    return added


_OR = re.compile(r"\s(?:ou|or)\s", re.IGNORECASE)
_AND = re.compile(r"\s(?:et|and)\s", re.IGNORECASE)


def _masked(text: str) -> str:
    """Parenthesised parts hidden (same length), so splits happen outside them."""
    return re.sub(r"\([^()]*\)", lambda m: "(" + "_" * (len(m.group()) - 2) + ")", text)


def alternative_segments(text: str) -> list[str]:
    """The parts of a line that list alternatives: 'Spring Boot ou Laravel', 'React, Angular
    ou Vue', '(PostgreSQL ou MySQL)'. A list joined by 'et' asks for everything; only the
    two items around its 'ou' are alternatives then."""
    _, separator, rest = label_parts(text)
    body = rest if separator else text
    segments: list[str] = []
    masked = _masked(body)
    start = 0
    for clause in re.split(r"[;]|\.\s", masked):
        end = start + len(clause)
        original, hidden = body[start:end], clause
        start = end + 1
        if not _OR.search(hidden):
            continue
        cuts = [0] + [m.end() for m in re.finditer(r",", hidden)]
        items = [
            original[a : b - 1 if b != len(hidden) else b]
            for a, b in zip(cuts, cuts[1:] + [len(hidden)], strict=True)
        ]
        with_or = next(i for i, item in enumerate(items) if _OR.search(_masked(item)))
        if _AND.search(hidden):
            chosen = [next(p for p in _AND.split(items[with_or]) if _OR.search(p))]
        else:
            chosen = items[: with_or + 1]
        segments.append(",".join(chosen))
    segments += [
        inner
        for inner in re.findall(r"\(([^()]*)\)", body)
        if _OR.search(f" {inner} ") or "/" in inner
    ]
    return segments


def _alternatives(requirements: list[Requirement]) -> None:
    """Group the requirements a line offers as alternatives (deterministic, ADR-058)."""
    by_source: dict[str, list[Requirement]] = {}
    for requirement in requirements:
        by_source.setdefault(requirement.source, []).append(requirement)
    count = 0
    for source, items in by_source.items():
        if len(items) < 2:
            continue
        for part in alternative_segments(source):
            members = [
                r
                for r in items
                if r.group is None
                and re.search(rf"(?<![\w.+#-]){re.escape(r.name)}(?![\w+#-])", part, re.IGNORECASE)
            ]
            if len(members) >= 2:
                count += 1
                for member in members:
                    member.group = f"alt-{count}"


def _learned_net(section: Section, known: set[str]) -> list[Requirement]:
    """Fourth net: skills learned by the evaluation agent (ADR-057), found as written."""
    if section.kind in NO_REQUIREMENTS:
        return []
    added: list[Requirement] = []
    for term, pattern in skill_patterns():
        for line in section.lines:
            found = pattern.search(line.text)
            if found is None or is_common_word_use(found.group(), line.text):
                continue
            normalized = normalized_name(term.term)
            if norm(normalized) in known:
                break
            known.add(norm(normalized))
            strength, reason = strength_of(found.group(), line, section.kind)
            added.append(
                Requirement(
                    name=found.group(),
                    normalized=normalized,
                    category=term.category,
                    strength=strength or DEFAULT_STRENGTH.get(section.kind, "mentioned"),
                    reason=f"learned ({term.learned_from}); "
                    + (reason or "section: " + section.kind),
                    source=line.text.strip(),
                    evidence=[line.id],
                )
            )
            break
    return added


def _merge(requirements: list[Requirement]) -> list[Requirement]:
    """One entry per skill; the strongest statement wins ('Missions' + 'Profil')."""
    best: dict[str, Requirement] = {}
    for requirement in requirements:
        key = norm(requirement.normalized or requirement.name)
        current = best.get(key)
        if current is None or RANK[requirement.strength] > RANK[current.strength]:
            if current is not None:
                requirement.evidence = requirement.evidence + [
                    e for e in current.evidence if e not in requirement.evidence
                ]
                requirement.aliases = _aliases(requirement, current)
            best[key] = requirement
        else:
            current.evidence += [e for e in requirement.evidence if e not in current.evidence]
            current.aliases = _aliases(current, requirement)
    return list(best.values())


def _aliases(kept: Requirement, other: Requirement) -> list[str]:
    """Other wordings of the same skill in the offer ('Natural Language Processing')."""
    names = [*kept.aliases, other.name, *other.aliases]
    return [n for n in dict.fromkeys(names) if norm(n) != norm(kept.name)]


def _is_constraint_clause(line: LayoutLine, name: str) -> bool:
    """The name sits in a constraint clause and is no known skill."""
    return is_constraint(_clause_of(line.text, name)) and not is_known(name)


def _clause_of(text: str, name: str) -> str:
    target = norm(name)
    for clause in re.split(r"(?<=[.;!?])\s+", text):
        if target in norm(clause):
            return clause
    return text


def _constraints(sections: list[Section]) -> list[str]:
    """Constraint clauses copied from the offer (0 token): availability, licence,
    agreement, mobility, work permit, place. Missions and benefits are not read."""
    found: list[str] = []
    for section in sections:
        if section.kind in {"responsibilities", "benefits", "company", "deliverables"}:
            continue
        for line in section.lines:
            for clause in re.split(r"(?<=[.;!?])\s+", line.text):
                if is_constraint(clause):
                    found.append(constraint_text(clause))
    return found


EXPERIENCE_STATEMENT = re.compile(
    r"\d|premiere experience|first experience|experience professionnelle|prior experience|"
    r"previous experience|debutante?s?|junior|sans experience|no experience|annees? d'experience"
)


_LIST_SPLIT = re.compile(r"\s*[,;]\s*|\s+(?:et|and)\s+(?=[^,;]+$)")


def _capital(text: str) -> str:
    return text[:1].upper() + text[1:]


_PARTICIPLE = re.compile(r"[a-zà-ÿ]+(?:é|ée|és|ées)\b")


def _items(text: str) -> list[str]:
    """'Code source, guide d'installation et rapport' -> 3 items; a sentence stays whole."""
    text = _LEADING_BULLET.sub("", text).strip().rstrip(".")
    parts = [part.strip() for part in _LIST_SPLIT.split(text) if part.strip()]
    # Deliverables are nouns: a part opening on a past participle ('testé', 'documentée')
    # means the commas enumerate adjectives of one sentence, which stays whole.
    participle = any(_PARTICIPLE.match(part) for part in parts[1:])
    if len(parts) > 1 and not participle and all(len(part.split()) <= 6 for part in parts):
        return [_capital(_ARTICLE.sub("", part)) for part in parts]
    return [text] if text else []


# 'Les livrables attendus sont le code source, un guide ... et le rapport de PFE.'
DELIVERABLES_SENTENCE = re.compile(
    r"\b(?:livrables?|deliverables?)(?:\s+attendus?|\s+expected)?\s*"
    r"(?:sont|seront|:|incluent|comprennent|are|include)\s+(.+)",
    re.IGNORECASE,
)
# 'une application' -> 'application' (not 'e application': the article ends at a space).
_ARTICLE = re.compile(r"^(?:l'\s*|(?:le|la|les|un|une|des|the|a|an)\s+)", re.IGNORECASE)


# A project card's description tells what is built; it is read for tools, but it is no
# objective of the intern (2026-12-07: the description was scored as two 'missions').
DESCRIPTION_HEADINGS = {
    "description", "description du projet", "presentation du projet", "le projet",
    "project description", "overview", "description du sujet", "presentation du sujet",
}  # fmt: skip
_SEGMENTS = re.compile(r"\s+[·|•–—-]\s+|\s+:\s+")


def _mission_lines(sections: list[Section]) -> list[str]:
    """Mission lines, bullets removed. A line a capture wrapped ('et produit une trame...',
    lower-case start, previous line not ended) is joined back to the previous one."""
    missions: list[str] = []
    for section in sections:
        if section.kind != "responsibilities":
            continue
        if norm(section.heading or "") in DESCRIPTION_HEADINGS:
            continue
        joinable = False
        for line in section.lines:
            if inline_kind(line) == "deliverables":
                continue
            text = _LEADING_BULLET.sub("", line.text).strip()
            bullet = text != line.text.strip()
            if missions and joinable and not bullet and text[:1].islower():
                missions[-1] = f"{missions[-1]} {text}"
            else:
                missions.append(text)
            joinable = not missions[-1].endswith((".", ";", ":", "!", "?"))
    return missions


def _degree_segment(text: str) -> str:
    """'Durée 6 mois · Plateforme Web · Profils 2 stagiaires BAC+5' -> the segment naming
    the degree; a plain education line is kept whole."""
    parts = [p.strip() for p in _SEGMENTS.split(text) if p.strip()]
    if len(parts) < 2:
        return text
    named = [p for p in parts if DEGREE_LINE.search(norm(p))]
    return " · ".join(named) if named else text


def deliverables(sections: list[Section]) -> list[str]:
    """Deliverables copied from the offer (0 token): a 'Livrables' section, or a
    'Livrables : a, b, c' line in any section. Nothing is invented when there is none."""
    found: list[str] = []
    for section in sections:
        for line in section.lines:
            label, _, rest = line.text.partition(":")
            if inline_kind(line) == "deliverables":  # 'Livrables : a, b', own section or not
                found += _items(rest)
            elif section.kind == "deliverables" and section.heading == label.strip() and rest:
                found += _items(rest)  # 'Résultats attendus : a, b', named by the role agent
            elif section.kind == "deliverables":
                found += _items(line.text)
            else:
                for clause in re.split(r"(?<=[.;!?])\s+", line.text):
                    stated = DELIVERABLES_SENTENCE.search(clause)
                    if stated:
                        found += [_ARTICLE.sub("", i) for i in _items(stated.group(1))]
    unique: dict[str, str] = {}
    for item in found:
        unique.setdefault(norm(item), item)
    return list(unique.values())


def with_stack_rule(sections: list[Section]) -> list[Section]:
    """The project's stack ('Environnement technique', 'Technologies : ...'): technologies
    the project names when the offer has its own skills section ('Compétences requises',
    'Atouts'); the requirements themselves when it has none (a project card, ADR-030).
    ADR-052: measured on subject-eval-v1, a stack read as mandatory next to a skills section
    made 'LangChain, FastAPI, Docker' obligatory and lowered the candidate's percentage."""
    if any(s.kind in {"requirements", "preferred"} for s in sections):
        return sections
    return [replace(s, kind="requirements") if s.kind == "stack" else s for s in sections]


def offer_reading(lines: list[LayoutLine]) -> DocumentReading:
    """The shared reader with the offer vocabulary: known section headings are never joined
    or removed; without geometry, a line opening on an infinitive (spaCy) starts a new item
    of a list without bullets, it does not continue the line above."""
    return read(
        lines,
        heading=lambda text: heading_kind(text) is not None,
        item=lambda text: bool(opens_on_infinitive(text)),
    )


def extract_offer(
    lines: list[LayoutLine],
    llm: LlmGateway | CascadeRouter,
    *,
    max_parallel: int = 1,
    roles: bool = True,
    reader: bool = True,
    review: bool = True,
) -> OfferExtraction:
    """`roles`: ask the section-role agent about headings the vocabulary does not know
    (one cached call, only when there are some; app/offers/roles.py, ADR-052)."""
    started = perf_counter()
    router = llm if isinstance(llm, CascadeRouter) else CascadeRouter([llm])
    # page, line, lines, pages (ADR-054); `reader=False` only to measure without it
    document = offer_reading(lines) if reader else DocumentReading(list(lines))
    lines = document.lines
    reading = read_roles(lines, router) if roles else RoleReading({}, {}, [])
    sections = with_stack_rule(segment(lines, reading.roles))
    header_lines = [line for s in sections if s.kind in HEADER_SOURCES for line in s.lines][:40]
    if not header_lines:
        header_lines = lines[:20]
    jobs: list[tuple[str, Section | None, list[LayoutLine]]] = [("header", None, header_lines)]
    # The top block (title, company, place) is read for requirements only when the offer has
    # no requirement section at all; otherwise it yields 'Stage PFE', 'Sfax' as 'skills'.
    structured = any(s.kind in REQUIREMENT_KINDS for s in sections)
    readable = [
        s
        for s in sections
        if s.kind not in NO_REQUIREMENTS and s.lines and not (structured and s.kind == "header")
    ]
    jobs += [("requirements", part, part.lines) for s in readable for part in _parts(s)]
    with ThreadPoolExecutor(max_workers=max(1, max_parallel)) as pool:
        outputs = list(
            pool.map(
                lambda job: _call(router, job[0], job[2], job[1].heading if job[1] else None),
                jobs,
            )
        )

    profile = OfferProfile()
    calls: list[OfferCall] = [
        OfferCall(task="roles", section=None, record=record) for record in reading.records
    ]
    requirements: list[Requirement] = []
    collected = Collected()
    failed = 0
    for (task, section, task_lines), (draft, records) in zip(jobs, outputs, strict=True):
        rejections: list[OfferRejection] = []
        if draft is None:
            failed += 1
        elif isinstance(draft, OfferHeaderDraft):
            values = _verify_header(draft, task_lines, rejections)
            for name, value in values.items():
                setattr(profile, name, value)
            _title_not_company(profile, lines, rejections)
            _title_from_layout(profile, document, rejections, _skill_lines(sections))
            if profile.education and is_constraint(profile.education):
                # 'Driving licence required' read as a degree ('licence'): observed.
                rejections.append(
                    OfferRejection(field="education", value=profile.education, reason="constraint")
                )
                profile.education = None
            if profile.experience and not EXPERIENCE_STATEMENT.search(norm(profile.experience)):
                # 'expérience avec Docker serait un plus' is a skill cue, not a duration.
                rejections.append(
                    OfferRejection(
                        field="experience", value=profile.experience, reason="not_a_duration"
                    )
                )
                profile.experience = None
        elif isinstance(draft, RequirementsDraft) and section is not None:
            requirements += _verify_requirements(draft, section, rejections, collected)
        for record in records:
            calls.append(
                OfferCall(
                    task=task,
                    section=section.heading if section else None,
                    record=record,
                    rejections=rejections if record is records[-1] else [],
                )
            )

    header_values = {
        norm(value)
        for value in (
            profile.title, profile.company, profile.location, profile.contract_type,
            profile.duration, profile.work_mode, profile.experience, profile.education,
        )
        if value
    }  # fmt: skip
    kept: list[Requirement] = []
    for requirement in requirements:
        # A header value or a duration/date/amount is not a skill.
        if norm(requirement.name) in header_values or (
            requirement.category != "technical" and NOT_A_SKILL.search(requirement.name)
        ):
            if calls:
                calls[0].rejections.append(
                    OfferRejection(
                        field="requirement", value=requirement.name, reason="not_a_skill"
                    )
                )
        elif is_not_skill(requirement.name) or is_not_skill(requirement.normalized or ""):
            if calls:  # a rule learned by the evaluation agent (ADR-057)
                calls[0].rejections.append(
                    OfferRejection(
                        field="requirement", value=requirement.name, reason="learned_not_skill"
                    )
                )
        else:
            kept.append(requirement)
    known = {norm(r.normalized or r.name) for r in kept}
    additions = [r for s in readable for r in _lexicon(s, known)]
    additions += [r for s in readable for r in _aliases_net(s, known)]
    additions += [r for s in readable for r in _stack_net(s, known)]
    additions += [r for s in readable for r in _learned_net(s, known)]
    profile.requirements = _merge(kept + additions)
    if profile.experience is None:
        # Deterministic fallback: '2 ans d'expérience' anywhere outside benefits.
        for line in (ln for s in sections if s.kind != "benefits" for ln in s.lines):
            if EXPERIENCE_LINE.search(norm(line.text)):
                profile.experience = _LEADING_BULLET.sub("", line.text).strip()
                break
    profile.experience_years_min = _years(profile.experience)
    if profile.education is None:
        # Deterministic fallback: the requirement line naming a degree, copied as written.
        for line in (ln for s in sections if s.kind in HEADER_SOURCES for ln in s.lines):
            if DEGREE_LINE.search(norm(line.text)) and not is_constraint(line.text):
                profile.education = _LEADING_BULLET.sub("", line.text).strip()
                break
    if profile.education is None and collected.qualifications:
        profile.education = collected.qualifications[0]
    if profile.education:
        profile.education = _degree_segment(profile.education)
    unique: dict[str, str] = {}
    for constraint in collected.constraints + _constraints(sections):
        if constraint:
            unique.setdefault(norm(constraint), constraint)
    profile.constraints = list(unique.values())
    profile.responsibilities = _mission_lines(sections)
    profile.deliverables = deliverables(sections)
    profile.sections = [
        OfferSection(
            kind=s.kind,
            heading=s.heading,
            evidence=s.heading_line_ids + [line.id for line in s.lines],
        )
        for s in sections
    ]
    checked: OfferReview | None = None
    if review and failed < len(jobs):
        # Second agent: checks the extraction, the extractor answers, the code decides.
        checked, review_records = review_offer(profile, sections, router)
        calls += [OfferCall(task="review", section=None, record=r) for r in review_records]
        profile.requirements = _merge(profile.requirements)
    contacts = [r for r in profile.requirements if CONTACT.search(r.name)]
    if contacts and calls:
        profile.requirements = [r for r in profile.requirements if r not in contacts]
        calls[0].rejections += [
            OfferRejection(field="requirement", value=r.name, reason="not_a_skill")
            for r in contacts
        ]
    _alternatives(profile.requirements)
    text = " ".join(line.text for line in lines[:60])
    nlp_model = shared().model if shared().available and is_french(text) else None
    records = [call.record for call in calls]
    status = "unavailable" if failed == len(jobs) else "degraded" if failed else "completed"
    fallback_model = records[0].model if records else ""
    model = next((r.model for r in records if r.status == "ok"), fallback_model)
    return OfferExtraction(
        model=model,
        prompt_version=PROMPT_VERSION,
        status=status,
        profile=profile,
        section_roles=reading.named,
        nlp_model=nlp_model,
        joined_lines=document.joined,
        review=checked,
        furniture_lines=[line.id for line in document.removed],
        extraction_version=extraction_version(model, shared().model),
        calls=calls,
        totals=OfferTotals(
            llm_calls=len(jobs)
            + int(bool(reading.records))
            + sum(1 for c in calls if c.task == "review"),
            cache_hits=sum(r.cache_hit for r in records),
            prompt_tokens=sum(r.prompt_tokens for r in records),
            completion_tokens=sum(r.completion_tokens for r in records),
            rejected_values=sum(len(c.rejections) for c in calls),
            lexicon_additions=len(additions),
            wall_ms=round((perf_counter() - started) * 1000, 3),
        ),
    )
