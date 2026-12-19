"""spaCy NLP for offers and subject sheets (ADR-053): a statistical French model
(fr_core_news_sm, already used for CVs, no new install) reads the grammar of the lines.

What it decides, each time instead of a regular expression:
- a line that opens on an infinitive is a task ('Déployer le service'): a 'deliverables'
  heading over such lines is in fact missions;
- a term the taxonomy does not know, inside a mission, is kept only when the model reads it
  as a name (PROPN or a named entity: 'Flutter') and dropped when it is a verb, an adjective
  or a common noun ('Collecter', 'chatbot', 'notification');
- a 'company' that is the title line of a subject with no named entity in it ('Plateforme de
  suivi des colis') is the title, not a company;
- the taxonomy's skills are marked as SKILL entities by an EntityRuler placed before the
  statistical NER, so a known tool is never read as a person or a place.

Small model, measured noise: a lone capitalised verb is often tagged PROPN, so a line is
read inside a carrier sentence ('Il faut déployer le service'): 19 of 20 synthetic mission
and deliverable lines classed right, no noun read as an infinitive. English text is not
analysed by this French model (rules apply). No text leaves the machine.
"""

from __future__ import annotations

import importlib
import logging
import re
from functools import lru_cache
from threading import Lock
from typing import Any, Literal

from app.extraction.grounding import norm

logger = logging.getLogger(__name__)

NLP_VERSION = "offer-nlp-v1"
_BULLET = re.compile(r"^\s*(?:[•·▪●◦*>✓✔➢➤→-]|\d+[.)])\s*")
_CARRIER = "Il faut "
_FRENCH = {"le", "la", "les", "des", "du", "une", "et", "pour", "avec", "dans", "en", "sur"}
_ENGLISH = {"the", "and", "with", "for", "of", "to", "in", "on", "an", "your", "you", "we"}
NAME_ENTITIES = {"ORG", "PER", "MISC", "LOC", "SKILL"}

TermRole = Literal["name", "common", "verb"]


class OfferNlp:
    """Lazy spaCy pipeline, shared by every request (calls serialised by a lock)."""

    def __init__(self, model: str) -> None:
        self.model = model
        self._nlp: Any = None
        self._failed = False
        self._lock = Lock()

    @property
    def available(self) -> bool:
        return bool(self.model) and self._load() is not None

    def _load(self) -> Any:
        if self._nlp is not None or self._failed or not self.model:
            return self._nlp
        with self._lock:
            if self._nlp is None and not self._failed:
                try:
                    spacy = importlib.import_module("spacy")
                    nlp = spacy.load(self.model)
                    ruler = nlp.add_pipe(
                        "entity_ruler", before="ner", config={"phrase_matcher_attr": "LOWER"}
                    )
                    ruler.add_patterns(_skill_patterns())
                    self._nlp = nlp
                except (ImportError, OSError, ValueError) as error:
                    logger.warning("offer NLP unavailable: %s", type(error).__name__)
                    self._failed = True
        return self._nlp

    def doc(self, text: str) -> Any:
        nlp = self._load()
        if nlp is None:
            return None
        with self._lock:
            return nlp(text)


def _skill_patterns() -> list[dict[str, Any]]:
    """Known tools and skills (taxonomy, aliases, extended technologies) as SKILL phrase
    patterns, tokenized by spaCy itself and compared in lower case ('scikit-learn')."""
    from app.documents.structured import EXTENDED_TECHNOLOGIES
    from app.matching.taxonomy import ALIASES, DOMAINS

    names = {name for group in DOMAINS.values() for name in group}
    names |= set(ALIASES) | set(EXTENDED_TECHNOLOGIES)
    return [{"label": "SKILL", "pattern": name} for name in sorted(names) if len(name) >= 2]


_shared = OfferNlp("fr_core_news_sm")


def configure(model: str) -> None:
    """Called at start-up from the settings ('' turns the NLP off: rules alone)."""
    global _shared
    if model != _shared.model:
        _shared = OfferNlp(model)
        _cached_doc.cache_clear()


def shared() -> OfferNlp:
    return _shared


def warm_up() -> bool:
    """Load the model ahead of the first offer (about 7 s on this machine)."""
    return _shared.available


@lru_cache(maxsize=4096)
def _cached_doc(text: str) -> Any:
    return _shared.doc(text)


def is_french(text: str) -> bool:
    words = [w for w in re.findall(r"[a-zà-ÿ']+", text.lower()) if len(w) > 1]
    french = sum(w in _FRENCH for w in words)
    english = sum(w in _ENGLISH for w in words)
    # No function word at all ('Strong communication skills'): not known to be French.
    return french > english or (french == english > 0)


def _body(text: str) -> str:
    return _BULLET.sub("", text).strip()


def opens_on_infinitive(text: str) -> bool | None:
    """'Déployer le service' -> True, 'Code source documenté' -> False; None without the
    model or for English text (the caller falls back to rules)."""
    body = _body(text)
    if not body or not is_french(body + " le"):
        return None
    doc = _cached_doc(_CARRIER + body[:1].lower() + body[1:])
    if doc is None or len(doc) < 3:
        return None
    token = doc[2]
    return token.pos_ in {"VERB", "AUX"} and "Inf" in token.morph.get("VerbForm")


def term_role(name: str, text: str, french: bool | None = None) -> TermRole | None:
    """How `name` is used in the line: a name ('Flutter', a tool, an organisation), a verb
    ('Collecter') or a common word ('chatbot'); None without the model or when not found."""
    body = _body(text)
    # `french`: the language of the whole document, when known (a short line has no clue).
    if not body or not (is_french(body) if french is None else french):
        return None
    doc = _cached_doc(body)
    if doc is None:
        return None
    target = norm(name)
    for start in range(len(doc)):
        for end in range(start + 1, min(len(doc), start + 8) + 1):
            span = doc[start:end]
            if norm(span.text) != target:
                continue
            if any(_names_it(e, span) for e in doc.ents) and not (
                span.start == 0 and span.root.pos_ == "VERB"
            ):
                return "name"
            if span.root.pos_ in {"VERB", "AUX"} or (
                span.start == 0 and "Inf" in span.root.morph.get("VerbForm")
            ):
                return "verb"
            if span.root.pos_ == "PROPN" and span.start > 0:
                return "name"
            return "common"
    return None


def _names_it(entity: Any, span: Any) -> bool:
    """An entity names the term when a SKILL covers all of it ('scikit-learn'), or when an
    entity inside it is written as a name ('modèle Transformers'); 'tableau de bord' holds
    the tool 'Tableau' in lower case: a common phrase, not the tool."""
    if entity.label_ not in NAME_ENTITIES or not (
        entity.start < span.end and span.start < entity.end
    ):
        return False
    if entity.label_ == "SKILL" and entity.start <= span.start and span.end <= entity.end:
        return True
    return any(c.isupper() or c.isdigit() for c in entity.text)


def named_entities(text: str) -> list[tuple[str, str]]:
    """(text, label) of the statistical and SKILL entities of a French line."""
    body = _body(text)
    if not body or not is_french(body):
        return []
    doc = _cached_doc(body)
    return [(e.text, e.label_) for e in doc.ents] if doc is not None else []
