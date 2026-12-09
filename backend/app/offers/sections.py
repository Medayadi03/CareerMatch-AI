"""Offer text -> lines -> sections, and the strength rules. Deterministic, no model call.

The strength of a requirement is decided by the offer's own words, in this order:
1. a cue next to the name: 'Docker (souhaité)', 'Python obligatoire';
2. a cue in the same clause: 'la connaissance de Docker serait un plus';
3. an inline label: 'Compétences appréciées : Docker, Kubernetes';
4. the section heading: 'Profil recherché' -> mandatory, 'Atouts' -> optional,
   'Missions' -> mentioned (a tool used in the job, not a stated requirement);
5. outside those sections, level wording ('maîtrise de', 'strong') -> mandatory.
Only when none applies does the model's opinion count.
"""

import re
from dataclasses import dataclass

from app.documents.layout import LayoutLine
from app.extraction.grounding import norm
from app.offers.models import OfferKind, Strength

HEADINGS: dict[str, OfferKind] = {}
for kind, names in {
    "company": (
        "qui sommes-nous",
        "qui sommes nous",
        "a propos",
        "a propos de nous",
        "l'entreprise",
        "entreprise",
        "about us",
        "about the company",
        "who we are",
        "presentation",
        "notre societe",
        "la societe",
        "contexte",
    ),
    "responsibilities": (
        "missions",
        "vos missions",
        "mission",
        "votre mission",
        "responsabilites",
        "vos responsabilites",
        "responsibilities",
        "your responsibilities",
        "description du poste",
        "le poste",
        "descriptif du poste",
        "taches",
        "what you'll do",
        "what you will do",
        "your role",
        "role",
        "the role",
        "activites",
        "description de la mission",
        "description du stage",
        "sujet du stage",
        "sujet",
        "objectifs",
        "objectif",
        "objectifs du stage",
        "objectives",
        "goals",
        # Project cards ('#AI-PROJECT' screenshots): the description says what is built.
        "description",
        "description du projet",
        "presentation du projet",
        "le projet",
        "project description",
        "overview",
    ),
    "deliverables": (
        "livrables",
        "livrable",
        "livrables attendus",
        "les livrables",
        "deliverables",
        "expected deliverables",
        "resultats attendus",
    ),
    "requirements": (
        "profil recherche",
        "profil",
        "votre profil",
        "competences requises",
        "competences",
        "competences techniques",
        "exigences",
        "prerequis",
        "requirements",
        "qualifications",
        "required qualifications",
        "required skills",
        "what we're looking for",
        "what we are looking for",
        "who you are",
        "must have",
        "must-have",
        "competences obligatoires",
        # The stack a project card asks for: the technologies the intern will use.
        "technologies",
        "technologies utilisees",
        "technologies et outils",
        "outils et technologies",
        "stack",
        "stack technique",
        "tech stack",
        "technical stack",
        "environnement technique",
        "technical environment",
        "outils",
        "tools",
        "savoir-faire",
        "savoir faire",
        "profil souhaite",
        "your profile",
        "skills",
        "hard skills",
        "soft skills",
        "savoir-etre",
        "savoir etre",
        "qualites",
        "qualites requises",
        "qualites attendues",
        "langues",
        "languages",
        "formation",
        "experience",
    ),
    "preferred": (
        "atouts",
        "un plus",
        "les plus",
        "nice to have",
        "nice-to-have",
        "bonus",
        "competences appreciees",
        "competences souhaitees",
        "preferred qualifications",
        "preferred skills",
        "pluses",
        "souhaite",
        "serait un plus",
        "optionnel",
        "optional",
    ),
    "benefits": (
        "avantages",
        "ce que nous offrons",
        "ce que nous proposons",
        "nous offrons",
        "benefits",
        "what we offer",
        "perks",
        "pourquoi nous rejoindre",
        "why join us",
        "remuneration",
        "salaire",
    ),
    "conditions": (
        "informations",
        "informations pratiques",
        "infos pratiques",
        "details",
        "conditions",
        "modalites",
        "details du poste",
        "job details",
        "type de contrat",
        "lieu",
    ),
}.items():
    for name in names:
        HEADINGS[name] = kind  # type: ignore[assignment]

DEFAULT_STRENGTH: dict[OfferKind, Strength] = {
    "requirements": "mandatory",
    "preferred": "optional",
    "responsibilities": "mentioned",
}

OPTIONAL_CUE = re.compile(
    r"\b(?:un plus|est un plus|serait un plus|atouts?|apprecie(?:e|s|es)?|souhaite(?:e|s|es)?|"
    r"souhaitable|ideale?ment|de preference|nice[ -]to[ -]have|bonus|preferred|"
    r"(?:is |would be )?a plus|desirable|optionnel(?:le)?|optional|plus apprecie)\b"
)
MANDATORY_CUE = re.compile(
    r"\b(?:obligatoires?|requise?s?|required|must|indispensables?|exige(?:e|s|es)?|"
    r"imperati(?:f|ve)s?|essentials?|mandatory|necessaires?)\b"
)
# Wording of level, not of obligation: 'Bonne maîtrise de K8s' under 'Atouts' stays optional.
WEAK_MANDATORY_CUE = re.compile(
    r"\b(?:maitris(?:e|ez|er|ant)|solides? connaissances?|strong|proficien(?:t|cy)|"
    r"experience (?:avec|en|with)|(?:avez|avoir) deja utilise)\b"
)
MISSION_CUE = re.compile(
    r"\b(?:le stagiaire|la stagiaire|le candidat retenu|vous serez charge|sera charge|"
    r"aura pour missions?|concevra|developpera|realisera|participera|mettra en place|"
    r"implementera|deploiera|you will (?:build|develop|design|work|create|implement)|"
    r"the intern will|will be responsible)\b"
)
FOOTER = re.compile(
    r"^(?:duree|duration|lieu|localisation|location|type de contrat|contrat|date de debut|"
    r"debut|start date|remuneration|salaire|gratification)\b(?!\s*:\s*$)"
)
_CLAUSE = re.compile(r"[;.!?]\s+|\s+[-–—]\s+|\n")
_BULLET = re.compile(r"^\s*(?:[•·▪●◦*>✓✔➢➤→-]|\d+[.)])\s+")


def heading_kind(text: str) -> OfferKind | None:
    key = norm(_BULLET.sub("", text)).rstrip(" :").strip()
    key = re.sub(r"^[^\w]+|[^\w']+$", "", key)
    return HEADINGS.get(key)


def text_lines(text: str) -> list[LayoutLine]:
    """Pasted offer text -> line records with stable ids (no geometry)."""
    lines: list[LayoutLine] = []
    offset = 0
    for raw in text.splitlines(keepends=True):
        value = raw.rstrip("\r\n")
        if value.strip():
            lines.append(
                LayoutLine(
                    id=f"o-l{len(lines) + 1}",
                    page=1,
                    block_id="text",
                    text=value.strip(),
                    start=offset,
                    end=offset + len(value),
                    bbox=(0.0, 0.0, 0.0, 0.0),
                    exact_geometry=False,
                )
            )
        offset += len(raw)
    return lines


@dataclass
class Section:
    index: int
    kind: OfferKind
    heading: str | None
    heading_line_ids: list[str]
    lines: list[LayoutLine]


def _looks_like_heading(line: LayoutLine) -> bool:
    text = _BULLET.sub("", line.text).strip()
    words = text.rstrip(":").split()
    if not words or len(words) > 6 or "," in text or re.search(r"\d", text):
        return False
    letters = [c for c in text if c.isalpha()]
    upper = len(letters) >= 4 and sum(c.isupper() for c in letters) / len(letters) > 0.9
    return text.endswith(":") or upper or line.bold


def segment(lines: list[LayoutLine]) -> list[Section]:
    sections: list[Section] = []
    current = Section(index=0, kind="header", heading=None, heading_line_ids=[], lines=[])
    for line in lines:
        label, separator, rest = line.text.partition(":")
        kind = heading_kind(line.text if not rest.strip() else "")
        if kind is None and _looks_like_heading(line) and not (separator and rest.strip()):
            kind = "other"
        if kind is None and current.kind != "conditions" and FOOTER.match(norm(line.text)):
            # 'Durée 6 mois · Plateforme Web · Profils 2 stagiaires': practical details,
            # neither a mission nor a skill.
            if current.lines or current.heading:
                sections.append(current)
            current = Section(len(sections), "conditions", None, [], [line])
            continue
        if kind is None:
            current.lines.append(line)
            continue
        if current.lines or current.heading:
            sections.append(current)
        current = Section(
            index=len(sections),
            kind=kind,
            heading=line.text.strip().rstrip(":").strip(),
            heading_line_ids=[line.id],
            lines=[],
        )
    if current.lines or current.heading:
        sections.append(current)
    return sections


def inline_kind(line: LayoutLine) -> OfferKind | None:
    """'Compétences appréciées : Docker' -> preferred; None without a known label."""
    label, separator, rest = line.text.partition(":")
    if not separator or not rest.strip() or len(label.split()) > 5:
        return None
    return heading_kind(label)


def _clause(text: str, name: str) -> str:
    """The clause of `text` that contains `name` (normalized)."""
    target = norm(name)
    for clause in _CLAUSE.split(text):
        if target in norm(clause):
            return clause
    return text


def strength_of(
    name: str, line: LayoutLine, section_kind: OfferKind
) -> tuple[Strength | None, str]:
    """(strength, reason) from the offer's own words; (None, '') when they say nothing."""
    text = line.text
    target = norm(name)
    # 1. A cue right after the name: 'Docker (souhaité)', 'Python obligatoire'.
    normalized = norm(text)
    position = normalized.find(target)
    if position >= 0:
        tail = normalized[position + len(target) : position + len(target) + 30]
        attached = re.match(r"\s*(?:\(([^)]*)\)|([^,;(]*))", tail)
        near = next((g for g in (attached.groups() if attached else ()) if g), "")
        if OPTIONAL_CUE.search(near):
            return "optional", f"cue: {near.strip()}"
        if re.match(r"\s*\(", tail) and MANDATORY_CUE.search(near):
            return "mandatory", f"cue: {near.strip()}"
    # 2. A cue in the same list segment: 'français et arabe obligatoires, anglais souhaité'.
    segment_text = next(
        (part for part in re.split(r",\s*", norm(_clause(text, name))) if target in part), ""
    )
    if cue := OPTIONAL_CUE.search(segment_text):
        return "optional", f"cue: {cue.group()}"
    if cue := MANDATORY_CUE.search(segment_text):
        return "mandatory", f"cue: {cue.group()}"
    # 3. A cue in the same clause ('Docker, Kubernetes serait un plus').
    clause = norm(_clause(text, name))
    if cue := OPTIONAL_CUE.search(clause):
        return "optional", f"cue: {cue.group()}"
    if cue := MANDATORY_CUE.search(clause):
        return "mandatory", f"cue: {cue.group()}"
    # 3. An inline label, then 4. the section heading.
    for kind, origin in ((inline_kind(line), "label"), (section_kind, "section")):
        if kind in DEFAULT_STRENGTH:
            return DEFAULT_STRENGTH[kind], f"{origin}: {kind}"
    # 5. Outside any section, a clause describing the job's tasks names tools used in the
    # job, not requirements: 'Le stagiaire concevra une API avec FastAPI' (ov04).
    if cue := MISSION_CUE.search(clause):
        return "mentioned", f"cue: {cue.group()}"
    # 6. Outside any requirement section, level wording still signals a requirement.
    if cue := WEAK_MANDATORY_CUE.search(clause):
        return "mandatory", f"cue: {cue.group()}"
    return None, ""
