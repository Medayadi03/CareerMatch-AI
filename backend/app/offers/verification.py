"""Technologies read on an offer capture: corrected or flagged, never invented.

A blurred screenshot makes Tesseract read 'FastAPt' for FastAPI. Without this check the
misread name became a new technology the candidate "lacks" (user report, 2026-12-06).
Deterministic and local (user's choice: no online lookup):
1. the OCR text is corrected token by token: one glyph confusion (t/I, m/rn, cl/d...) or a
   small edit distance to a known technology, dictionary words excluded;
2. each requirement the model extracted is checked again: a known name stays, a close one
   is renamed (the read form is kept as an alias), a tool-like name found in no lexicon
   is marked `unverified`: shown with a warning, not scored.
"""

from functools import lru_cache

from app.ats.spelling import _damerau, _in_dictionary, canonical_technologies, tech_key
from app.documents.ocr import CONFUSIONS
from app.extraction.grounding import norm
from app.matching.taxonomy import DOMAINS, canonical, normalize_skill, requirement_kind
from app.offers.models import OfferProfile, Requirement


@lru_cache(maxsize=1)
def technology_lexicon() -> dict[str, str]:
    """Casefolded name -> official spelling: taxonomy, extraction lexicon, ATS list."""
    names = {name for names in DOMAINS.values() for name in names}
    names |= set(canonical_technologies().values())
    return {name.casefold(): name for name in names}


def is_known(name: str) -> bool:
    value = canonical(normalize_skill(name))
    return (
        value.casefold() in technology_lexicon()
        or norm(value) in {norm(n) for n in technology_lexicon().values()}
        or requirement_kind(name) in {"domain", "generic"}
    )


def closest_technology(token: str) -> str | None:
    """Official spelling of a misread technology, or None ('FastAPt' -> 'FastAPI')."""
    lexicon = technology_lexicon()
    if token.casefold() in lexicon:
        return None
    for wrong, right in CONFUSIONS:
        start = token.find(wrong)
        while start != -1:
            candidate = token[:start] + right + token[start + len(wrong) :]
            if candidate.casefold() in lexicon:
                return lexicon[candidate.casefold()]
            start = token.find(wrong, start + 1)
    return _nearest(token)


def _nearest(token: str) -> str | None:
    """Closest technology by edit distance: 1 edit up to 7 letters, 2 from 8. A word of
    the French or English dictionary is never changed ('Stage', 'docker' vs 'docket').
    Only the exact dictionary is consulted: derivation rules would accept 'Dockr'."""
    key = tech_key(token)
    if len(key) < 5 or not key.isalpha() or _in_dictionary(token.casefold()):
        return None
    limit = 1 if len(key) < 8 else 2
    best: tuple[int, str] | None = None
    for name in technology_lexicon().values():
        other = tech_key(name)
        if len(other) < 5 or not other.isalpha() or abs(len(other) - len(key)) > limit:
            continue
        distance = _damerau(key, other)
        if 0 < distance <= limit and (best is None or distance < best[0]):
            best = (distance, name)
    return best[1] if best else None


def verify_requirements(profile: OfferProfile) -> tuple[list[str], list[str]]:
    """Check the extracted technologies of an image offer. Returns (corrections,
    unverified names). Renamed duplicates are merged into the existing requirement."""
    corrections: list[str] = []
    unverified: list[str] = []
    kept: list[Requirement] = []
    by_name: dict[str, Requirement] = {}
    for requirement in profile.requirements:
        if requirement.category in {"soft_skill", "language"} or is_known(requirement.name):
            kept.append(requirement)
            by_name.setdefault(norm(canonical(requirement.name)), requirement)
            continue
        fixed = closest_technology(requirement.name.strip())
        if fixed:
            corrections.append(f"{requirement.name} -> {fixed}")
            existing = by_name.get(norm(fixed))
            if existing is not None:
                existing.aliases = list(dict.fromkeys([*existing.aliases, requirement.name]))
                continue
            requirement = requirement.model_copy(
                update={
                    "name": fixed,
                    "normalized": fixed,
                    "aliases": list(dict.fromkeys([*requirement.aliases, requirement.name])),
                    "reason": f"{requirement.reason}; lecture OCR corrigée ({requirement.name})",
                }
            )
            by_name[norm(fixed)] = requirement
        elif requirement_kind(requirement.name) == "technology":
            # Tool-shaped ('FastAPt', 'Kubemetes2') yet in no lexicon: maybe a misread.
            requirement = requirement.model_copy(update={"unverified": True})
            unverified.append(requirement.name)
        kept.append(requirement)
    profile.requirements = kept
    return corrections, unverified
