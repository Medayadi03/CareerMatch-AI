"""Is an extracted term a skill (technology or field), or noise? A small trained judge.

User's choice (2026-12-08): a local classifier, trained on synthetic labelled terms, used
to rerank and filter the skills extracted from a CV or an offer (text, PDF or image).
- Features: the bge-m3 vector of the term (meaning: 'Supabase' sits near databases,
  'trame de réponse' near office nouns) + 11 shape features (digits, inner capitals,
  dictionary words, stop words, stray punctuation such as 'Ftd)').
- Model: logistic regression trained by scripts/train_skill_judge.py (scikit-learn, train
  group only). Its weights are a JSON file read here in pure Python: no pickle, no new
  runtime dependency.
- Decision: a name of the taxonomy or of the shared lexicon is kept as is (exact, known);
  any other term is kept when the judge's probability reaches the threshold chosen on the
  training data (never on the evaluation set).
The probability ranks terms; it is not a proof that the candidate masters the skill.
"""

import json
import math
import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Protocol

from app.ats.spelling import ENGLISH_STOPWORDS, FRENCH_STOPWORDS, _in_dictionary

WEIGHTS = Path(__file__).with_name("data") / "skill-judge-v1.json"
SHAPE_FEATURES = (
    "words", "length", "digit", "symbol", "inner_capital", "acronym", "upper_start",
    "dictionary", "stopwords", "non_alnum", "stray_punctuation",
)  # fmt: skip
_WORD = re.compile(r"[^\W\d_]+(?:['’-][^\W\d_]+)*")


class Embedder(Protocol):
    def embed(self, texts: list[str]) -> list[list[float]]: ...


def shape_features(term: str) -> list[float]:
    """Spelling clues, each in [0, 1]."""
    text = term.strip()
    words = text.split()
    letters = _WORD.findall(text)
    known = [w for w in letters if _in_dictionary(w.casefold())]
    stop = [w for w in letters if w.casefold() in FRENCH_STOPWORDS | ENGLISH_STOPWORDS]
    other = [c for c in text if not (c.isalnum() or c.isspace())]
    return [
        min(len(words), 5) / 5,
        min(len(text), 30) / 30,
        float(any(c.isdigit() for c in text)),
        float(bool(re.search(r"[.#+/]", text))),
        float(bool(re.search(r"[a-z][A-Z]", text))),
        float(any(len(w) >= 2 and w.isupper() for w in words)),
        float(text[:1].isupper()),
        len(known) / len(letters) if letters else 0.0,
        len(stop) / len(words) if words else 0.0,
        len(other) / len(text) if text else 0.0,
        float(bool(re.search(r"[)»«(\]\[}{|]", text)) and not re.search(r"\(.*\)", text)),
    ]


def embedding_text(term: str) -> str:
    """What is embedded: the term as written, spaces unified (training uses the same)."""
    return " ".join(term.split()) or term


def features(term: str, vector: list[float]) -> list[float]:
    return [*vector, *shape_features(term)]


@dataclass(frozen=True)
class Weights:
    version: str
    embedding_model: str
    coef: tuple[float, ...]
    intercept: float
    threshold: float


@lru_cache(maxsize=1)
def load_weights(path: Path = WEIGHTS) -> Weights | None:
    """None when the judge has not been trained yet: the rules decide alone."""
    if not path.is_file():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    return Weights(
        version=str(data["version"]),
        embedding_model=str(data["embedding_model"]),
        coef=tuple(float(c) for c in data["coef"]),
        intercept=float(data["intercept"]),
        threshold=float(data["threshold"]),
    )


def probability(weights: Weights, row: list[float]) -> float:
    if len(row) != len(weights.coef):
        raise ValueError(f"expected {len(weights.coef)} features, got {len(row)}")
    z = weights.intercept + sum(c * x for c, x in zip(weights.coef, row, strict=True))
    return 1 / (1 + math.exp(-z)) if z > -60 else 0.0


@dataclass(frozen=True)
class Verdict:
    term: str
    kept: bool
    score: float  # probability of being a skill; 1.0 for a known name
    reason: str  # 'connu', 'generique', 'contrainte', 'juge' or 'regles' (no weights)


class SkillJudge:
    def __init__(self, embedder: Embedder, weights: Weights | None = None) -> None:
        self.embedder = embedder
        self.weights = weights if weights is not None else load_weights()

    def judge(self, terms: list[str]) -> list[Verdict]:
        from app.matching.taxonomy import is_known_name, requirement_kind
        from app.offers.entities import is_constraint

        verdicts: dict[str, Verdict] = {}
        unknown = []
        for term in terms:
            if is_known_name(term):
                verdicts[term] = Verdict(term, True, 1.0, "connu")
            elif requirement_kind(term) == "generic":
                # 'Engineering', 'Software', 'Bac+5': the rules already know these are no
                # skill; the judge never overrides them.
                verdicts[term] = Verdict(term, False, 0.0, "generique")
            elif is_constraint(term):
                # 'Permis B', 'Mobilité nationale': the offer rules already read these as
                # administrative constraints; the classifier kept them (2026-12-08).
                verdicts[term] = Verdict(term, False, 0.0, "contrainte")
            else:
                unknown.append(term)
        if unknown and self.weights is None:
            for term in unknown:
                kept = requirement_kind(term) in {"technology", "domain"}
                verdicts[term] = Verdict(term, kept, float(kept), "regles")
        elif unknown and self.weights is not None:
            vectors = self.embedder.embed([embedding_text(t) for t in unknown])
            for term, vector in zip(unknown, vectors, strict=True):
                score = probability(self.weights, features(term, vector))
                verdicts[term] = Verdict(term, score >= self.weights.threshold, score, "juge")
        return [verdicts[t] for t in terms]
