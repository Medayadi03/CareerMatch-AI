"""ESCO links of the taxonomy skills, read from the versioned snapshot (offline).

Built once by scripts/build_esco_snapshot.py from the public ESCO API with taxonomy names
only, exact label matches only. Used to:
- show the ESCO concept (URI, label, equivalent or broader) of a requirement;
- recognise ESCO labels and synonyms as aliases ('utiliser l'apprentissage automatique'
  -> Machine Learning) when the hand-written aliases do not know them;
- widen the semantic search queries.
© European Union, ESCO — reuse authorised with attribution (Decision 2011/833/EU).
"""

import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

from app.extraction.grounding import norm

SNAPSHOT = Path(__file__).resolve().parent / "data" / "esco-snapshot.json"
# Exact-label homonyms found by reading the snapshot: same word, other concept. Excluded
# here so the versioned snapshot stays the raw API answer (docs/SEMANTIC_MATCHING.md).
HOMONYMS = {
    "Transformers": "ESCO 'transformers' = electrical machines, not the NLP architecture",
    "Spark": "ESCO 'SPARK' = the Ada-based language, not Apache Spark",
}
QUALIFIER = re.compile(r"\s*\([^)]*\)")


def strip_qualifier(label: str) -> str:
    """'Python (programmation informatique)' -> 'Python': the qualifier is ESCO
    disambiguation, and its words ('informatique') would pollute a lexical search."""
    return QUALIFIER.sub("", label).strip()


def _initials(text: str) -> str:
    return "".join(word[0] for word in re.findall(r"[a-z0-9]+", norm(text)))


def relation(name: str, entry: dict[str, Any]) -> Literal["equivalent", "broader"]:
    """equivalent: the preferred label is the skill itself or its acronym ('NLP' <->
    'natural language processing'); broader: the name only matched an alternative label
    of a wider concept ('Git' -> 'tools for software configuration management')."""
    key = norm(name)
    for label in (entry.get("label_en"), entry.get("label_fr")):
        if not label:
            continue
        value = norm(strip_qualifier(label))
        if key == value or key.replace(" ", "") == _initials(label) or value == _initials(name):
            return "equivalent"
    return "broader"


@lru_cache(maxsize=1)
def snapshot() -> dict[str, Any]:
    if not SNAPSHOT.is_file():
        return {"concepts": {}}
    data: dict[str, Any] = json.loads(SNAPSHOT.read_text(encoding="utf-8"))
    data["concepts"] = {
        name: {**entry, "relation": relation(name, entry)}
        for name, entry in data.get("concepts", {}).items()
        if name not in HOMONYMS
    }
    return data


def esco_entry(name: str) -> dict[str, Any] | None:
    entry: dict[str, Any] | None = snapshot()["concepts"].get(name)
    return entry


def esco_labels(name: str) -> list[str]:
    """Labels of an EQUIVALENT concept, qualifiers removed. A broader concept's labels
    ('source control' for Git) are not synonyms: they never widen a search."""
    entry = esco_entry(name)
    if entry is None or entry.get("relation") != "equivalent":
        return []
    labels = [*entry.get("labels_fr", []), *entry.get("labels_en", [])]
    return list(dict.fromkeys(strip_qualifier(label) for label in labels if label))


@lru_cache(maxsize=1)
def esco_aliases() -> dict[str, str]:
    """Normalised ESCO label -> taxonomy skill, equivalent concepts only. A label shared
    by two skills is dropped (ambiguous), and so is any label shorter than 3 characters."""
    seen: dict[str, set[str]] = {}
    for name in snapshot()["concepts"]:
        for label in esco_labels(name):
            key = norm(label)
            if len(key) >= 3:
                seen.setdefault(key, set()).add(name)
    return {key: next(iter(names)) for key, names in seen.items() if len(names) == 1}
