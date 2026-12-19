"""Rules learned by the evaluation agent (ADR-057), applied by the extraction pipeline.

Two lists, written by `scripts/eval_learn.py --apply` after a human accepted them:
- skills: a tool or skill the pipeline missed; found again in any offer (whole word, as
  written) by a deterministic net, with the strength the offer's words give it;
- not_skills: a value the pipeline kept but is never a skill; rejected and traced.
Every entry keeps where it was learned (`learned_from`). The file's hash enters the
extraction version, so offers extracted with older rules are extracted again.
"""

from __future__ import annotations

import hashlib
import re
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from app.extraction.grounding import norm

LEARNED_FILE = Path(__file__).with_name("learned_terms.json")


class LearnedTerm(BaseModel):
    term: str = Field(min_length=1, max_length=80)
    learned_from: str = Field(description="corpus/case where the error was seen")
    category: Literal["technical", "domain"] = "technical"


class LearnedRules(BaseModel):
    about: str = ""
    skills: list[LearnedTerm] = Field(default_factory=list)
    not_skills: list[LearnedTerm] = Field(default_factory=list)


def load(path: Path = LEARNED_FILE) -> LearnedRules:
    if not path.exists():
        return LearnedRules()
    return LearnedRules.model_validate_json(path.read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def rules() -> LearnedRules:
    return load()


@lru_cache(maxsize=1)
def learned_version() -> str:
    content = LEARNED_FILE.read_bytes() if LEARNED_FILE.exists() else b""
    return hashlib.sha256(content).hexdigest()[:12]


def is_not_skill(name: str) -> bool:
    return norm(name) in {norm(t.term) for t in rules().not_skills}


def skill_pattern(term: str) -> re.Pattern[str]:
    return re.compile(rf"(?<![\w.+#-]){re.escape(term)}(?![\w+#-])", re.IGNORECASE)


@lru_cache(maxsize=1)
def skill_patterns() -> tuple[tuple[LearnedTerm, re.Pattern[str]], ...]:
    return tuple((t, skill_pattern(t.term)) for t in rules().skills)
