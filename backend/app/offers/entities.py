"""Entity classification of offer items: skill, mission, constraint, qualification, noise.

The model proposes names; this module (deterministic, 0 token) decides what each one IS:
- skill: a technology, a field, a soft skill, a language, a certification -> requirement;
- qualification: a degree or a student status ('Computer science student') -> education;
- constraint: availability, licence, internship agreement, mobility, work permit, place
  -> profile.constraints (never compared with skills: a CV cannot prove most of them);
- mission verb / deliverable / generic word / fragment -> rejected, with the reason traced.
Each rule was written from an observed error (datasets/offer-eval-v2).
"""

import re
from functools import lru_cache

from app.documents.structured import EXTENDED_CANONICAL
from app.extraction.grounding import norm
from app.matching.taxonomy import DOMAINS, LANGUAGES, canonical, normalize_skill

# Words that name no skill on their own ('outils de développement', 'modern tools').
GENERIC_WORDS = {
    "developpement", "development", "developper", "outil", "outils", "tool", "tools",
    "technologie", "technologies", "technology", "programmation", "programming",
    "fondamentaux", "fundamentals", "bases", "basics", "langage", "langages", "languages",
    "fonctionnalite", "fonctionnalites", "feature", "features", "stack", "logiciel",
    "logiciels", "software", "application", "applications", "solution", "solutions", "code",
    "informatique", "computer", "nouveau", "nouveaux", "nouvelle", "nouvelles", "new",
    "modern", "moderne", "modernes", "bon", "bonne", "bonnes", "solide", "solides", "solid",
    "good", "strong", "connaissance", "connaissances", "knowledge", "competence",
    "competences", "skill", "skills", "systeme", "systemes", "systems", "projet", "projets",
    "project", "projects", "environnement", "environment", "digital", "numerique",
    "technique", "techniques", "technical", "it", "et", "and", "de", "des", "du", "of", "the",
    "les", "la", "le", "en", "in", "across", "web", "etc", "divers", "various", "pipeline",
    "pipelines", "assistant", "plateforme", "platform", "api", "apis", "test", "tests",
    "testing",
}  # fmt: skip
# Head nouns of documents to produce: deliverables, not skills.
DOCUMENT = re.compile(
    r"\b(?:rapports?|reports?|documentation|guides?|livrables?|deliverables?|presentations?|"
    r"demonstrations?|demos?|soutenance|code source|source code|manuels?|compte[- ]rendus?|"
    r"slides|cahier des charges|specifications?)\b"
)
CONSTRAINT = re.compile(
    r"\b(?:permis|driving licen[cs]e|licence de conduire|convention de stage|"
    r"disponib\w*|available|availability|mobilite|mobility|relocat\w*|deplacements?|"
    r"travel\w*|eligible to work|work permit|autorisation de travail|visa|nationalite|"
    r"nationality|base(?:e)? a|based in|resid\w*|horaires?|shifts?|teletravail impossible)\b"
)
QUALIFICATION = re.compile(
    r"\b(?:etudiante?s?|students?|eleves? ingenieurs?|bac\s*\+\s*\d|master|licence|"
    r"bachelor|diplome|degree|cycle ingenieur|ecole d'ingenieurs?|graduate|undergraduate)\b"
)
# 'Développer', 'Concevoir', 'Build': a task, not a skill.
MISSION_VERB = re.compile(
    r"^(?:developper|concevoir|participer|realiser|rediger|mettre en place|mettre|assurer|"
    r"contribuer|presenter|analyser|implementer|deployer|maintenir|build|write|work|develop|"
    r"design|present|implement|deploy|maintain|contribute|create|creer)$"
)
FRAGMENT_EDGE = {"de", "des", "du", "d", "et", "ou", "en", "a", "of", "and", "or", "the", "with"}
STOPWORDS = FRAGMENT_EDGE | {"la", "le", "les", "l", "un", "une", "in", "to", "for", "pour"}


def _words(name: str) -> list[str]:
    return re.findall(r"[a-z0-9+#./]+", norm(name))


def is_generic(name: str) -> bool:
    """True when every word is generic: 'outils de développement', 'programming
    fundamentals'. A known technology ('API REST' -> REST) is never generic."""
    words = _words(name)
    if not words or canonical(name) != name.strip():
        return False
    return all(w in GENERIC_WORDS or w in STOPWORDS for w in words)


def is_fragment(name: str) -> bool:
    """'Bonne connaissance des', 'Python, SQL, etc.', 'et/ou': not a complete name."""
    words = _words(name)
    raw = name.strip()
    return (
        not words
        or words[0] in FRAGMENT_EDGE
        or words[-1] in FRAGMENT_EDGE
        or "etc" in words
        or raw.endswith((":", ",", "/", "-"))
        or raw.casefold() in {"and/or", "et/ou"}
        or len(words) > 6
    )


def is_deliverable(name: str) -> bool:
    return bool(DOCUMENT.search(norm(name)))


def is_constraint(text: str) -> bool:
    return bool(CONSTRAINT.search(norm(text)))


def is_qualification(name: str) -> bool:
    key = norm(name)
    return bool(QUALIFICATION.search(key)) and not CONSTRAINT.search(key)


def is_degree_field(line: str, name: str) -> bool:
    """'Formation Bac+5 en sécurité informatique': the name is the degree's field.
    'Étudiant en informatique, maîtrise de Python': Python is NOT (after a comma)."""
    text = norm(line)
    degree = QUALIFICATION.search(text)
    if degree is None:
        return False
    after = text[degree.end() :]
    return bool(re.match(rf"[^,;]*?\b(?:en|in|de|d'|of)\s+{re.escape(norm(name))}", after))


def is_mission_verb(name: str) -> bool:
    return bool(MISSION_VERB.match(norm(name).strip()))


def classify(name: str, category: str) -> str:
    """'skill' | 'qualification' | 'constraint' | 'mission_verb' | 'deliverable' |
    'generic' | 'fragment' (the last five are rejection reasons)."""
    if is_constraint(name):
        return "constraint"
    if category != "language" and is_qualification(name):
        return "qualification"
    if is_mission_verb(name):
        return "mission_verb"
    if is_deliverable(name):
        return "deliverable"
    if is_fragment(name):
        return "fragment"
    if is_generic(name):
        return "generic"
    return "skill"


def constraint_text(line: str) -> str:
    """The constraint as written, without its bullet or a 'Conditions :' label."""
    text = re.sub(r"^\s*(?:[•·▪●◦*>✓✔➢➤→-]|\d+[.)])\s+", "", line).strip()
    label, separator, rest = text.partition(":")
    if separator and rest.strip() and len(label.split()) <= 3 and not is_constraint(label):
        text = rest.strip()
    return text.rstrip(" .;")


@lru_cache(maxsize=1)
def _known_names() -> dict[str, str]:
    """Normalized key -> spelling, for every name the taxonomy or the lexicon knows."""
    names = {norm(n): n for values in DOMAINS.values() for n in values}
    names |= {norm(n): n for n in EXTENDED_CANONICAL.values()}
    return names


def _known(span: str) -> str | None:
    key = norm(span)
    if key in LANGUAGES:
        return LANGUAGES[key]
    value = canonical(span)
    if value != span.strip():
        return value
    return _known_names().get(key)


def is_known(name: str) -> bool:
    """A name the taxonomy, its aliases, the languages or the lexicon know."""
    return _known(name.strip()) is not None


def normalized_name(name: str) -> str:
    """Normalized skill: taxonomy first, then the known core of a longer name when the
    other words are generic ('pipeline RAG' -> 'RAG', 'Python 3' -> 'Python')."""
    value = normalize_skill(name)
    if value != name.strip():
        return value
    tokens = name.split()
    for size in range(len(tokens) - 1, 0, -1):
        for start in range(len(tokens) - size + 1):
            span = " ".join(tokens[start : start + size]).strip(",;()")
            core = _known(span)
            rest = tokens[:start] + tokens[start + size :]
            if core and all(norm(w) in GENERIC_WORDS or norm(w) in STOPWORDS for w in rest):
                return core
    return value
