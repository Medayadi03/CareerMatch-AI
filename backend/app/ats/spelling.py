"""Language errors and technology spelling, as an ATS and a careful reader see them.

- Language: a word is reported only if it is unknown in BOTH the French and the English
  dictionaries (CVs mix both), is not a technology or IT jargon, and is not a proper noun
  taken from the verified profile (names, companies, cities). Dictionary: pyspellchecker
  (MIT, word frequency lists, no statistical model). Grammar is NOT checked.
- Deterministic NLP (user's choice, 2026-12-06), so a correct word is not "corrected":
  - language of EACH line (function words, French accents), not only of the whole CV;
    a correction is only proposed in the line's language ('observabilité' in a French
    sentence never becomes English 'observability');
  - derivational morphology: prefixes ('pretrained' = pre + trained, 'préentraîné') and
    suffix families ('observabilité' <- 'observable', 'containerization' <- 'container');
  - elisions ('l’apprentissage', 'd’images') are split before any check, and a
    technology is never assembled from a function word ('et l' is not 'ETL').
- Technologies: compared with their official spelling ('Pytorch' -> 'PyTorch',
  'Fast API' -> 'FastAPI', 'Kubernets' -> 'Kubernetes'). An ATS matching literal keywords
  may miss a misspelt one; a recruiter reads it as carelessness.
"""

import re
import unicodedata
from functools import lru_cache

from spellchecker import SpellChecker

from app.ats.models import LanguageIssue, TechSpellingIssue
from app.documents.layout import LayoutLine
from app.documents.structured import EXTENDED_TECHNOLOGIES
from app.matching.taxonomy import DOMAINS

EXTRA_TECHNOLOGIES = (
    "GitHub", "GitLab", "Bitbucket", "Matplotlib", "Seaborn", "Plotly", "Jupyter", "Postman",
    "Jira", "GraphQL", "LinkedIn", "Bootstrap", "Tailwind CSS", "Firebase", "Flutter", "Dart",
    "MATLAB", "Arduino", "Raspberry Pi", "Selenium", "Pytest", "JUnit", "Maven", "Nginx",
    "SQLAlchemy", "Pydantic", "Celery", "RabbitMQ", "Supabase", "Vercel", "Heroku", "Swagger",
    "OpenAPI", "WordPress", "PowerShell", "VS Code", "IntelliJ", "Windows", "macOS", "Ubuntu",
    "ChatGPT", "Copilot", "Hugging Face", "LangSmith", "ONNX", "CUDA", "JSON", "YAML",
)  # fmt: skip
# Single letters / words that are also ordinary words: never checked for case.
AMBIGUOUS = {"go", "r", "c", "rest", "express", "net", "soc", "agents", "s3", "dart"}

JARGON = {
    "chatbot", "chatbots", "dataset", "datasets", "framework", "frameworks", "backend",
    "frontend", "fullstack", "devops", "mlops", "workflow", "workflows", "dashboard",
    "dashboards", "scraping", "microservice", "microservices", "api", "apis", "cloud",
    "startup", "hackathon", "hackathons", "freelance", "opensource", "benchmark",
    "benchmarks", "finetuning", "prompt", "prompts", "embedding", "embeddings",
    "tokenization", "tokenisation", "pipeline", "pipelines", "data", "responsive",
    "template", "templates", "plugin", "plugins", "web", "blockchain", "datawarehouse",
    "datalake", "etl", "kpi", "kpis", "scrum", "agile", "kanban", "sprint", "sprints",
    "reporting", "dataviz", "pentest", "pentesting", "iot", "firmware", "middleware",
    "runtime", "debug", "debugging", "refactoring", "linter", "versioning", "multi",
    "agents", "agentique", "agentic", "chunking", "reranking", "retrieval", "fine", "tuning",
    "inference", "quantization", "quantisation", "deployment", "dockerisation",
    "conteneurisation", "containerisation", "monitoring", "scalable", "scalabilité",
    "cybersécurité", "e-commerce", "ecommerce", "low-code", "no-code",
    "smartphone", "smartphones", "mobile", "big", "ux", "ui", "ml", "ia", "ai", "nlp", "llm",
    "llms", "rag", "crud", "jwt", "oauth", "saas", "erp", "crm", "gpu", "cpu", "gpt", "bert",
    # Added 2026-12-03 after false positives on the synthetic CV corpus.
    "tech", "fintech", "edtech", "devsecops", "serverless", "homelab", "datathon", "bootcamp",
    "upskilling", "coworking", "webinar", "meetup", "stack", "techno", "technos", "resize",
    "resizer", "resizing",
    # Month abbreviations ('févr. 2026', 'Sept 2025').
    "janv", "fevr", "févr", "avr", "juil", "sept", "oct", "nov", "déc", "dec", "jan", "feb",
    "mar", "apr", "jun", "jul", "aug", "sep",
}  # fmt: skip

_WORD = re.compile(r"[A-Za-zÀ-ÖØ-öø-ÿ]+(?:['’-][A-Za-zÀ-ÖØ-öø-ÿ]+)*")
_TOKEN = re.compile(r"[A-Za-zÀ-ÖØ-öø-ÿ0-9][A-Za-zÀ-ÖØ-öø-ÿ0-9.+#/_-]*")
_SKIP_LINE = re.compile(r"@|https?://|www\.|\.(?:com|org|net|io|dev|fr|tn)\b", re.IGNORECASE)


def _strip_accents(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))


def tech_key(text: str) -> str:
    """'Fast API' / 'fast-api' / 'FastAPI' -> 'fastapi'; 'Node.js' -> 'nodejs'."""
    return re.sub(r"[\s._-]", "", text.casefold())


@lru_cache(maxsize=1)
def canonical_technologies() -> dict[str, str]:
    names = {name for names in DOMAINS.values() for name in names}
    names |= set(EXTENDED_TECHNOLOGIES) | set(EXTRA_TECHNOLOGIES)
    table: dict[str, str] = {}
    for name in sorted(names):
        key = tech_key(name)
        # Field names ('Machine Learning', 'réseaux') are not product names to spell-check.
        if len(key) >= 2 and key not in AMBIGUOUS and not re.search(r"[àâçéèêëîïôûù ]", name):
            table[key] = name
    return table


@lru_cache(maxsize=2)
def dictionary(language: str) -> SpellChecker:
    return SpellChecker(language=language)


def _in_dictionary(lower: str) -> bool:
    return bool(dictionary("fr").known([lower]) or dictionary("en").known([lower]))


# Inflections the frequency lists often lack: 'ingénieure' (feminine), 'conteneurisée'
# (participle of 'conteneuriser'), 'resizer' (resize + r), 'Serverless' (server + less).
_SUFFIXES = (
    ("ées", ("er", "é")), ("ée", ("er", "é")), ("és", ("er", "é")), ("é", ("er",)),
    ("es", ("", "e")), ("s", ("",)), ("e", ("",)), ("x", ("",)), ("ers", ("", "e")),
    ("er", ("", "e")), ("r", ("",)), ("ed", ("", "e")), ("ing", ("", "e")), ("less", ("",)),
    ("ful", ("",)),
)  # fmt: skip


PREFIXES = (
    "pre", "pré", "re", "ré", "post", "multi", "co", "auto", "sub", "sous", "non", "inter",
    "over", "under", "un", "de", "dé", "sur", "micro", "macro", "hyper", "semi", "mini",
    "self", "cross", "meta", "méta", "bi", "tri", "mono", "poly", "anti", "contre", "out",
)  # fmt: skip
# Derived word -> base it is built on ('observabilité' <- 'observable').
DERIVATIONS = (
    ("abilité", ("able",)), ("ibilité", ("ible",)), ("ité", ("e", "")), ("isation", ("iser", "")),
    ("isations", ("iser", "")), ("ement", ("e", "")), ("ements", ("e", "")), ("iste", ("isme", "")),
    ("ability", ("able",)), ("ibility", ("ible",)), ("ity", ("e", "")), ("ization", ("ize", "")),
    ("isation", ("ise", "")), ("izations", ("ize", "")), ("ness", ("",)), ("ment", ("",)),
    ("ments", ("",)), ("ly", ("",)), ("able", ("e", "")),
)  # fmt: skip


def _derived(lower: str) -> bool:
    """Prefix + known word ('pretrained', 'préentraîné', 'multimodal'), or a regular
    derivation of a known base ('observabilité', 'scalability')."""
    for prefix in PREFIXES:
        rest = lower[len(prefix) :].lstrip("-")
        if lower.startswith(prefix) and len(rest) >= 4 and _known(rest, depth=1):
            return True
    for suffix, bases in DERIVATIONS:
        stem = lower[: -len(suffix)]
        if (
            lower.endswith(suffix)
            and len(stem) >= 3
            and any(_in_dictionary(stem + b) for b in bases)
        ):
            return True
    return False


def _known(word: str, depth: int = 0) -> bool:
    lower = word.casefold()
    if _in_dictionary(lower):
        return True
    if depth == 0 and _derived(lower):
        return True
    for suffix, replacements in _SUFFIXES:
        if lower.endswith(suffix) and len(lower) - len(suffix) >= 3:
            stem = lower[: -len(suffix)]
            if any(_in_dictionary(stem + r) for r in replacements):
                return True
    # Compound of two known words: 'homelab', 'datathon', 'chatbot'.
    return any(
        _in_dictionary(lower[:i]) and _in_dictionary(lower[i:]) for i in range(3, len(lower) - 2)
    )


FRENCH_STOPWORDS = {
    "le", "la", "les", "de", "des", "du", "et", "en", "avec", "pour", "sur", "dans", "une",
    "un", "chez", "au", "aux", "par", "d", "l", "à", "est", "mon", "ma", "mes",
}  # fmt: skip
ENGLISH_STOPWORDS = {
    "the", "and", "with", "for", "of", "in", "on", "to", "at", "a", "an", "by", "from", "my",
    "is", "using",
}  # fmt: skip


def _function_word(token: str) -> bool:
    low = token.casefold().strip("'’")
    return len(low) == 1 or low in FRENCH_STOPWORDS or low in ENGLISH_STOPWORDS


FRENCH_LETTERS = re.compile(r"[àâçéèêëîïôûùœ]", re.IGNORECASE)


def line_language(text: str, default: str) -> str:
    """Language of one line: function words first, French accents next, else the CV's.
    'Developed a pipeline with pretrained CNNs' is English inside a French CV."""
    words = [w.casefold() for w in re.findall(r"[A-Za-zÀ-ÿ]+", text)]
    french = sum(w in FRENCH_STOPWORDS for w in words)
    english = sum(w in ENGLISH_STOPWORDS for w in words)
    if french != english:
        return "fr" if french > english else "en"
    if FRENCH_LETTERS.search(text):
        return "fr"
    return default


def detect_language(lines: list[LayoutLine]) -> str:
    """Function words decide (dictionary hits fail on French written without accents)."""
    words = [w.casefold() for line in lines for w in re.findall(r"[A-Za-zÀ-ÿ]+", line.text)]
    french = sum(w in FRENCH_STOPWORDS for w in words)
    english = sum(w in ENGLISH_STOPWORDS for w in words)
    return "en" if english > french else "fr"


def _damerau(a: str, b: str) -> int:
    """Optimal string alignment distance (transpositions count as 1: 'Pyhton')."""
    rows = [[0] * (len(b) + 1) for _ in range(len(a) + 1)]
    for i in range(len(a) + 1):
        rows[i][0] = i
    for j in range(len(b) + 1):
        rows[0][j] = j
    for i in range(1, len(a) + 1):
        for j in range(1, len(b) + 1):
            cost = 0 if a[i - 1] == b[j - 1] else 1
            rows[i][j] = min(rows[i - 1][j] + 1, rows[i][j - 1] + 1, rows[i - 1][j - 1] + cost)
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                rows[i][j] = min(rows[i][j], rows[i - 2][j - 2] + 1)
    return rows[-1][-1]


def _typo_of(token: str) -> str | None:
    """Closest technology for an unknown word ('Kubernets' -> 'Kubernetes')."""
    key = tech_key(token)
    if len(key) < 5 or not key.isalpha() or _known(token):
        return None
    limit = 1 if len(key) < 8 else 2
    best: tuple[int, str] | None = None
    for other, name in canonical_technologies().items():
        if abs(len(other) - len(key)) > limit or not other.isalpha() or len(other) < 5:
            continue
        distance = _damerau(key, other)
        if 0 < distance <= limit and (best is None or distance < best[0]):
            best = (distance, name)
    return best[1] if best else None


def _context(line: LayoutLine) -> str:
    text = line.text.strip()
    return text if len(text) <= 100 else text[:97] + "..."


def technology_spelling(lines: list[LayoutLine]) -> tuple[list[TechSpellingIssue], set[str]]:
    """(issues, line_id:token positions used by technologies, to skip in language check)."""
    table = canonical_technologies()
    issues: list[TechSpellingIssue] = []
    seen: set[tuple[str, str]] = set()
    used: set[str] = set()
    for line in lines:
        if _SKIP_LINE.search(line.text):
            continue
        tokens = [
            (m.start(), m.end(), m.group().rstrip(".,;:)")) for m in _TOKEN.finditer(line.text)
        ]
        index = 0
        while index < len(tokens):
            matched = False
            for size in (3, 2, 1):
                window = tokens[index : index + size]
                if len(window) < size:
                    continue
                if size > 1 and any(_function_word(t) for _, _, t in window):
                    continue  # 'et l' + 'apprentissage' is French, not 'ETL'
                surface = line.text[window[0][0] : window[-1][0] + len(window[-1][2])]
                canonical = table.get(tech_key(surface))
                if canonical is None:
                    continue
                matched = True
                used |= {f"{line.id}:{start}" for start, _, _ in window}
                kind = _spelling_kind(surface, canonical)
                if kind and (surface, canonical) not in seen:
                    seen.add((surface, canonical))
                    issues.append(
                        TechSpellingIssue(
                            line_id=line.id,
                            found=surface,
                            correct=canonical,
                            kind=kind,
                            context=_context(line),
                        )
                    )
                index += size
                break
            if matched:
                continue
            start, _, token = tokens[index]
            typo = _typo_of(token)
            if typo and (token, typo) not in seen:
                seen.add((token, typo))
                used.add(f"{line.id}:{start}")
                issues.append(
                    TechSpellingIssue(
                        line_id=line.id,
                        found=token,
                        correct=typo,
                        kind="faute_de_frappe",
                        context=_context(line),
                    )
                )
            index += 1
    return issues, used


def _spelling_kind(surface: str, canonical: str) -> str | None:
    if surface == canonical:
        return None
    if surface.casefold() == canonical.casefold():
        if canonical.islower() and surface[:1].isupper() and surface[1:] == canonical[1:]:
            return None  # 'Pandas' at the start of a phrase: sentence case is fine
        if surface.islower() and _known(canonical):
            return None  # 'python' could be the animal, 'spark' a word: too ambiguous
        return "casse"
    return "forme"  # spacing or punctuation differs: 'Fast API', 'NodeJS'


def language_issues(
    lines: list[LayoutLine],
    proper_nouns: set[str],
    skip_tokens: set[str],
    cv_language: str = "fr",
) -> list[LanguageIssue]:
    issues: list[LanguageIssue] = []
    seen: set[str] = set()
    tech_keys = set(canonical_technologies())
    for line in lines:
        if _SKIP_LINE.search(line.text):
            continue
        language = line_language(line.text, cv_language)
        for match in _WORD.finditer(line.text):
            word = match.group()
            if f"{line.id}:{match.start()}" in skip_tokens:
                continue
            for part in re.split(r"['’-]", word):
                issue = _check_word(
                    part, word, line, proper_nouns, tech_keys, match.start(), language
                )
                if issue and issue.word.casefold() not in seen:
                    seen.add(issue.word.casefold())
                    issues.append(issue)
    return issues


def _check_word(
    part: str,
    word: str,
    line: LayoutLine,
    proper_nouns: set[str],
    tech_keys: set[str],
    position: int,
    cv_language: str = "fr",
) -> LanguageIssue | None:
    lower = part.casefold()
    if len(part) < 4 or part.isupper() or any(c.isupper() for c in part[1:]):
        return None  # acronyms (RAG), camelCase (FastAPI): not prose words
    if lower in JARGON or word.casefold() in JARGON or tech_key(part) in tech_keys:
        return None
    if lower in proper_nouns:
        return None
    if part[0].isupper():
        at_start = line.text.strip().startswith(word) or line.text[:position].rstrip()[-1:] in {
            ".",
            ":",
            "•",
            "-",
            "|",
        }
        if not at_start:
            return None  # capitalised inside a phrase: a proper noun ('Datalab')
    if _known(part):
        return _missing_accent(part, line) if cv_language == "fr" else None
    suggestion = _best_correction(lower, cv_language)
    if not suggestion or suggestion == lower:
        return None
    if part[0].isupper():
        suggestion = suggestion[:1].upper() + suggestion[1:]
    kind = "accent" if _strip_accents(suggestion).casefold() == lower else "orthographe"
    if kind == "orthographe":
        # A real typo is ONE edit away ('performences'); two edits away is usually jargon
        # or a name the dictionary lacks ('homelab' -> 'homeland', 'Fortinet' -> 'Fortune').
        distance = _damerau(_strip_accents(lower), _strip_accents(suggestion.casefold()))
        if distance != 1 or part[0].isupper():
            return None  # a capitalised unknown word may be a brand: only accents reported
    return LanguageIssue(
        line_id=line.id, word=part, suggestion=suggestion, kind=kind, context=_context(line)
    )


@lru_cache(maxsize=2)
def plain_index(language: str) -> dict[str, tuple[str, int]]:
    """Accent-free form -> (most frequent word, frequency). Built once per language.

    Replaces pyspellchecker's correction(), which explores two edits in both languages
    and took minutes on a CV; here one lookup finds an accent fix ('developpement' ->
    'développement') and one edit of the accent-free form finds a typo."""
    index: dict[str, tuple[str, int]] = {}
    for word, count in dictionary(language).word_frequency.dictionary.items():
        key = _strip_accents(word)
        if key not in index or count > index[key][1]:
            index[key] = (word, count)
    return index


_LETTERS = "abcdefghijklmnopqrstuvwxyz"


def _edits1(word: str) -> set[str]:
    splits = [(word[:i], word[i:]) for i in range(len(word) + 1)]
    deletes = {a + b[1:] for a, b in splits if b}
    transposes = {a + b[1] + b[0] + b[2:] for a, b in splits if len(b) > 1}
    replaces = {a + c + b[1:] for a, b in splits if b for c in _LETTERS}
    inserts = {a + c + b for a, b in splits for c in _LETTERS}
    return deletes | transposes | replaces | inserts


def _best_correction(lower: str, cv_language: str = "fr") -> str | None:
    """Accent fix first (same letters), else the most frequent word ONE edit away from the
    accent-free form, in French or English ('databse' -> 'database'). When both languages
    give the same word up to accents ('expérience' / 'experience'), the CV's language wins."""
    plain = _strip_accents(lower)
    # A word written with French accents is French: never "corrected" into English
    # ('observabilité' -> 'observability' was reported). Without accents, a CV mixes both
    # languages ('databse' in a French line), the line's language first.
    order: tuple[str, ...] = (
        ("fr",) if plain != lower else (cv_language, "en" if cv_language == "fr" else "fr")
    )
    for language in order:
        hit = plain_index(language).get(plain)
        if hit and hit[0] != lower:
            return hit[0]
    best: dict[str, tuple[int, str]] = {}
    for language in order:
        index = plain_index(language)
        for edit in _edits1(plain):
            hit = index.get(edit)
            if hit and (language not in best or hit[1] > best[language][0]):
                best[language] = (hit[1], hit[0])
    if not best:
        return None
    if len(best) == 2 and _strip_accents(best["fr"][1]) == _strip_accents(best["en"][1]):
        return best[cv_language][1]
    # Frequencies of two languages are not comparable: normalise by each list's total.
    totals = {lang: dictionary(lang).word_frequency.total_words for lang in best}
    return max(best.items(), key=lambda kv: kv[1][0] / totals[kv[0]])[1][1]


def _missing_accent(part: str, line: LayoutLine) -> LanguageIssue | None:
    """French CV, word valid only in English but a French word minus its accents.

    'amelioration' is English, yet in a French sentence it is 'amélioration' without accent.
    Only accent-only differences are reported: 'performance' or 'data' stay untouched.
    """
    lower = part.casefold()
    if dictionary("fr").known([lower]):
        return None
    hit = plain_index("fr").get(lower)
    french = hit[0] if hit else None
    if not french or french == lower or _strip_accents(french) != lower:
        return None
    if part[0].isupper():
        french = french[:1].upper() + french[1:]
    return LanguageIssue(
        line_id=line.id, word=part, suggestion=french, kind="accent", context=_context(line)
    )
