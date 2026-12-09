"""Cross-validation of an image offer read by two engines (user's choice, 2026-12-07).

The VLM reads blurred captures far better than Tesseract (95 % vs 30 % of technologies on
the benchmark), but where it cannot read it may write a real, plausible name that is not
on the image ('Python', 'Celery' for 'n8n', 'Qdrant'). A lexicon cannot catch that: the
name is spelled correctly. Tesseract never invents; it breaks words ('FastAPt').
So the VLM text feeds the extraction, and Tesseract is the witness:
- a technology requirement also seen in Tesseract's text (exactly, or as a close misread
  such as 'Pyth0n' or 'FastAPt') is confirmed and scored;
- one seen by the VLM alone is kept, shown 'à confirmer', and NOT scored (`unverified`);
- a known technology seen by Tesseract alone is reported (the VLM may have skipped it),
  never added: the user checks the capture.
Deterministic, local, 0 token.
"""

import re
from time import perf_counter

from app.ats.spelling import _damerau, tech_key
from app.documents.ocr import OcrInfo
from app.documents.vision import VisionError, VisionReader
from app.extraction.grounding import norm
from app.matching.taxonomy import canonical, requirement_kind
from app.offers.models import OfferProfile, Requirement
from app.offers.verification import technology_lexicon

_WORD = re.compile(r"[\w+#.]+")
NOT_CHECKED = {"soft_skill", "language"}


def _literal(name: str, text: str) -> bool:
    words = r"\s*".join(re.escape(w) for w in name.split())
    return re.search(rf"(?<![\w.]){words}(?![\w+#])", text, re.IGNORECASE) is not None


def _tolerance(length: int) -> int:
    """Edits allowed between a name and its misread: none under 4 letters ('n8n', 'Go'),
    then 1 up to 6, 2 up to 9, 3 beyond ('Elasticsearch')."""
    return 0 if length < 4 else 1 if length <= 6 else 2 if length <= 9 else 3


def witnessed(name: str, witness: str) -> bool:
    """Did the other engine read this name: whole word, or 1 to 3 consecutive tokens whose
    letters are within a few edits of it ('FastAPt', 'Kubemetes', 'Power Bl')?"""
    if _literal(name, witness):
        return True
    key = tech_key(name)
    limit = _tolerance(len(key))
    if limit == 0:
        return False
    tokens = [t.strip(".") for t in _WORD.findall(witness)]
    for size in (1, 2, 3):
        for start in range(len(tokens) - size + 1):
            other = tech_key("".join(tokens[start : start + size]))
            if abs(len(other) - len(key)) <= limit and _damerau(key, other) <= limit:
                return True
    return False


def _forms(requirement: Requirement) -> list[str]:
    forms = [requirement.name, *requirement.aliases]
    if requirement.normalized:
        forms.append(requirement.normalized)
    return list(dict.fromkeys(f for f in forms if f.strip()))


def _checked(requirement: Requirement) -> bool:
    if requirement.category in NOT_CHECKED:
        return False
    known = canonical(requirement.name).casefold() in technology_lexicon()
    return known or requirement_kind(requirement.name) == "technology"


def cross_check(profile: OfferProfile, witness: str) -> tuple[list[str], list[str]]:
    """Mark technologies the witness did not read. Returns (unconfirmed, confirmed_unknown):
    - unconfirmed: read by the VLM alone -> `unverified`, shown, not scored;
    - confirmed_unknown: names absent from every lexicon but read identically by both
      engines (e.g. 'n8n'): not a misread, so the 'mal lue' flag is lifted."""
    unconfirmed: list[str] = []
    confirmed_unknown: list[str] = []
    for index, requirement in enumerate(profile.requirements):
        if not _checked(requirement):
            continue
        if any(witnessed(form, witness) for form in _forms(requirement)):
            if requirement.unverified and _literal(requirement.name, witness):
                profile.requirements[index] = requirement.model_copy(update={"unverified": False})
                confirmed_unknown.append(requirement.name)
            continue
        profile.requirements[index] = requirement.model_copy(
            update={
                "unverified": True,
                "reason": f"{requirement.reason}; lu par le VLM seul, non confirmé par Tesseract",
            }
        )
        unconfirmed.append(requirement.name)
    return unconfirmed, confirmed_unknown


def lexicon_names(text: str) -> list[str]:
    """Known technologies written in a text (whole words, 3 letters or more)."""
    return [
        name for name in technology_lexicon().values() if len(name) > 2 and _literal(name, text)
    ]


def witness_only(primary: str, witness: str) -> list[str]:
    """Known technologies Tesseract read but the VLM text lacks (maybe skipped by it)."""
    found = {norm(n) for n in lexicon_names(primary)}
    return sorted(
        name
        for name in lexicon_names(witness)
        if norm(name) not in found and not witnessed(name, primary)
    )


def read_with_vision(
    vision: VisionReader | None, image: bytes, info: OcrInfo
) -> tuple[str | None, OcrInfo]:
    """The VLM's text (None if unavailable) and the OCR info completed. When the VLM is off,
    unreachable or returns almost nothing, the offer is read by Tesseract alone, as before."""
    if vision is None:
        return None, info
    started = perf_counter()
    try:
        text = vision.read(image)
    except VisionError as error:
        return None, info.model_copy(update={"vision_error": str(error)})
    elapsed = round((perf_counter() - started) * 1000, 1)
    if len(text.strip()) < 50:
        return None, info.model_copy(
            update={"vision_error": "vision_empty_text", "vision_ms": elapsed}
        )
    return text, info.model_copy(
        update={
            "engine": f"{vision.model} + tesseract",
            "vision_model": vision.model,
            "vision_ms": elapsed,
            "lines": len(text.splitlines()),
            "characters": len(text),
        }
    )
