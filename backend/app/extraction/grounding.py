"""Deterministic verification and normalization of LLM drafts.

The model proposes; this module decides. A value survives only if its normalized form
occurs in the cited source lines. Normalizations (dates, CEFR) are computed by code,
never asked from the model.
"""

import re
import unicodedata

from app.documents.layout import LayoutLine
from app.extraction.models import DateRange

_DASHES = dict.fromkeys(map(ord, "‐‑‒–—―−"), "-")
_BULLET = re.compile(r"^[\s•·▪●◦\-*–—>]+")


def norm(text: str) -> str:
    """Casefold, strip accents, unify dashes/quotes/spaces, drop leading bullets."""
    # '|' is also the separator the prompt renderer inserts for alignment gaps.
    value = _BULLET.sub("", text.translate(_DASHES).replace("’", "'").replace("|", " "))
    value = unicodedata.normalize("NFKD", value.casefold())
    value = "".join(c for c in value if not unicodedata.combining(c))
    value = re.sub(r"\s+", " ", value).strip()
    return value.strip(" .;,")


def find_lines(value: str, lines: list[LayoutLine], *, whole_word: bool = False) -> list[int]:
    """Indices of lines supporting `value`, allowing one value to span consecutive lines.

    `whole_word` rejects fragments such as 'XG' inside 'XGBoost' (names, not prose).
    """
    target = norm(value)
    if not target:
        return []
    pattern = re.compile(r"(?<!\w)" + re.escape(target) + r"(?!\w)") if whole_word else None

    def contains(text: str) -> bool:
        return bool(pattern.search(text)) if pattern else target in text

    normalized = [norm(line.text) for line in lines]
    for index, text in enumerate(normalized):
        if contains(text):
            return [index]
    # Wrapped bullet or title: try windows of up to three consecutive lines.
    for size in (2, 3):
        for index in range(len(lines) - size + 1):
            if contains(" ".join(normalized[index : index + size])):
                return list(range(index, index + size))
    return []


MONTHS = {
    "jan": 1, "janv": 1, "janvier": 1, "january": 1,
    "feb": 2, "fev": 2, "fevr": 2, "fevrier": 2, "february": 2,
    "mar": 3, "mars": 3, "march": 3,
    "apr": 4, "avr": 4, "avril": 4, "april": 4,
    "may": 5, "mai": 5,
    "jun": 6, "juin": 6, "june": 6,
    "jul": 7, "juil": 7, "juillet": 7, "july": 7,
    "aug": 8, "aou": 8, "aout": 8, "august": 8,
    "sep": 9, "sept": 9, "septembre": 9, "september": 9,
    "oct": 10, "octobre": 10, "october": 10,
    "nov": 11, "novembre": 11, "november": 11,
    "dec": 12, "decembre": 12, "december": 12,
}  # fmt: skip
CURRENT = re.compile(
    r"\b(?:present|aujourd'hui|actuel(?:lement)?|en cours|current|now|ongoing|today)\b"
)
POINT = re.compile(
    r"(?:(?P<month>[a-z]{3,9})\.?\s+|(?P<num>\d{1,2})\s*/\s*)?(?P<year>(?:19|20)\d{2})"
)


def parse_dates(raw: str) -> DateRange:
    text = norm(raw)
    points: list[str] = []
    for match in POINT.finditer(text):
        year = match["year"]
        month = MONTHS.get(match["month"] or "") if match["month"] else None
        if match["num"] and 1 <= int(match["num"]) <= 12:
            month = int(match["num"])
        points.append(f"{year}-{month:02d}" if month else year)
    current = bool(CURRENT.search(text))
    if not points:
        return DateRange(raw=raw, is_current=current)
    start = points[0]
    end = None if current else (points[1] if len(points) > 1 else points[0])
    return DateRange(raw=raw, start=start, end=end, is_current=current)


CEFR = re.compile(r"\b([abc][12])\b")
NATIVE = re.compile(r"\b(?:maternelle|native|natif|native speaker|mother tongue)\b")


def cefr_level(text: str) -> str | None:
    """Only explicit CEFR codes or native/bilingual wording; 'courant' is not mapped."""
    value = norm(text)
    if NATIVE.search(value):
        return "native"
    match = CEFR.search(value)
    return match.group(1).upper() if match else None


def join_lines(texts: list[str]) -> str:
    """Join wrapped lines; 'méca-' + 'nique' -> 'mécanique'."""
    result = ""
    for text in (t.strip() for t in texts):
        if result.endswith("-") and text[:1].islower():
            result = result[:-1] + text
        else:
            result = f"{result} {text}".strip()
    return result


# Tools that are also ordinary words (2026-12-08: 'Mettre en place un tableau de bord' gave
# the BI tool Tableau in an offer; same rule for the CV). Written in lower case, or inside
# a fixed phrase, the word is meant;
# the tool is written with its capital ('Tableau, Power BI'). Explicit list on purpose:
# 'python' or 'docker' in lower case still name the tools in offers.
COMMON_WORD_TOOLS = frozenset(
    {"tableau", "spark", "rust", "helm", "flask", "snowflake", "prometheus", "vue"}
)
FIXED_PHRASES = re.compile(r"\btableaux? de bord\b", re.IGNORECASE)


def is_common_word_use(name: str, line: str) -> bool:
    """True when every occurrence of `name` in `line` is the ordinary word, not the tool."""
    if norm(name) not in COMMON_WORD_TOOLS:
        return False
    text = FIXED_PHRASES.sub(" ", line)
    occurrences = re.finditer(rf"(?<!\w){re.escape(name)}(?!\w)", text, re.IGNORECASE)
    return not any(match.group()[0].isupper() for match in occurrences)
