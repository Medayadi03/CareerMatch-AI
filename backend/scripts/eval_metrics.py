"""Field-level scoring of an extracted profile against a gold profile.

Every atomic fact (identity field, entry field, technology, skill, language, ...) is a
true positive, false positive or false negative. Categories are reported separately and
micro-averaged into one overall P/R/F1, so configurations compare on a single number
without hiding where they differ.
"""

import re
from typing import Any

from pydantic import BaseModel

from app.documents.profile_models import ResumeProfile
from app.extraction.grounding import norm, parse_dates
from app.extraction.models import CandidateProfile


class Counts(BaseModel):
    tp: int = 0
    fp: int = 0
    fn: int = 0

    def add(self, other: "Counts") -> None:
        self.tp, self.fp, self.fn = self.tp + other.tp, self.fp + other.fp, self.fn + other.fn

    @property
    def precision(self) -> float:
        return self.tp / (self.tp + self.fp) if self.tp + self.fp else 1.0

    @property
    def recall(self) -> float:
        return self.tp / (self.tp + self.fn) if self.tp + self.fn else 1.0

    @property
    def f1(self) -> float:
        p, r = self.precision, self.recall
        return 2 * p * r / (p + r) if p + r else 0.0

    def summary(self) -> dict[str, float | int]:
        return {
            "tp": self.tp,
            "fp": self.fp,
            "fn": self.fn,
            "precision": round(self.precision, 4),
            "recall": round(self.recall, 4),
            "f1": round(self.f1, 4),
        }


CATEGORIES = (
    "identity",
    "contacts",
    "presentation",
    "entries",
    "entry_fields",
    "technologies",
    "subsections",
    "skills",
    "skill_categories",
    "skill_assertions",
    "languages",
    "certifications",
)
IDENTITY_FIELDS = ("full_name", "headline", "location", "target_role")
CONTACT_FIELDS = ("email", "phone", "linkedin", "github", "portfolio")


def _url(value: str) -> str:
    return re.sub(r"^(https?://)?(www\.)?", "", value.strip().casefold()).rstrip("/")


def _same(field: str, gold: str, pred: str) -> bool:
    if field == "phone":
        return re.sub(r"\D", "", gold) == re.sub(r"\D", "", pred)
    if field in {"linkedin", "github", "portfolio"}:
        return _url(gold) == _url(pred)
    return norm(gold) == norm(pred)


def _scalar(gold: str | None, pred: str | None, field: str = "") -> Counts:
    """Gold absent -> not scored (ambiguous fields such as target_role are optional)."""
    if gold is None:
        return Counts()
    if pred and _same(field, gold, pred):
        return Counts(tp=1)
    return Counts(fn=1, fp=1 if pred else 0)


def _set(gold: list[str], pred: list[str]) -> tuple[Counts, list[tuple[str, str]]]:
    gold_keys = {norm(g): g for g in gold}
    pred_keys = {norm(p): p for p in pred if norm(p)}
    matched = [(gold_keys[k], pred_keys[k]) for k in gold_keys.keys() & pred_keys.keys()]
    return (
        Counts(
            tp=len(matched),
            fp=len(pred_keys.keys() - gold_keys.keys()),
            fn=len(gold_keys.keys() - pred_keys.keys()),
        ),
        matched,
    )


def _token_f1(gold: str, pred: str) -> float:
    g, p = norm(gold).split(), norm(pred).split()
    common = sum(min(g.count(t), p.count(t)) for t in set(g))
    return 2 * common / (len(g) + len(p)) if g and p else 0.0


def _title_match(gold: str, pred: str | None) -> bool:
    if not pred:
        return False
    g, p = norm(gold), norm(pred)
    return g == p or (len(p) >= 4 and (p in g or g in p))


def score(gold: dict[str, Any], pred: dict[str, Any]) -> dict[str, Counts]:
    """`pred` uses the same normalized shape as gold (see adapters below)."""
    counts = {name: Counts() for name in CATEGORIES}
    for field in IDENTITY_FIELDS:
        counts["identity"].add(_scalar(gold["identity"][field], pred["identity"].get(field)))
    for field in CONTACT_FIELDS:
        counts["contacts"].add(_scalar(gold["identity"][field], pred["identity"].get(field), field))
    gold_text, pred_text = gold["identity"]["presentation"], pred["identity"].get("presentation")
    if gold_text:
        ok = bool(pred_text) and _token_f1(gold_text, pred_text) >= 0.9
        counts["presentation"].add(Counts(tp=1) if ok else Counts(fn=1, fp=int(bool(pred_text))))

    for kind, gold_entries in gold["entries"].items():
        remaining = list(pred["entries"].get(kind, []))
        for expected in gold_entries:
            found = next(
                (p for p in remaining if _title_match(expected["title"], p["title"])), None
            )
            if found is None:
                counts["entries"].fn += 1
                counts["technologies"].fn += len(expected["technologies"])
                continue
            remaining.remove(found)
            counts["entries"].tp += 1
            for field in ("organization", "location", "start", "subsection"):
                counts["entry_fields"].add(_scalar(expected[field], found.get(field)))
            end = "current" if expected["is_current"] else expected["end"]
            got_end = "current" if found.get("is_current") else found.get("end")
            counts["entry_fields"].add(_scalar(end, got_end))
            if expected["organization"] is None and found.get("organization"):
                counts["entry_fields"].fp += 1
            counts["technologies"].add(_set(expected["technologies"], found["technologies"])[0])
        counts["entries"].fp += len(remaining)

    counts["subsections"].add(
        _set(
            [f"{k} {t}" for k, t in gold["subsections"]],
            [f"{k} {t}" for k, t in pred["subsections"]],
        )[0]
    )
    skill_counts, matched = _set(
        [s["name"] for s in gold["skills"]], [s["name"] for s in pred["skills"]]
    )
    counts["skills"].add(skill_counts)
    gold_skills = {norm(s["name"]): s for s in gold["skills"]}
    pred_skills = {norm(s["name"]): s for s in pred["skills"]}
    for name, _ in matched:
        expected, found = gold_skills[norm(name)], pred_skills[norm(name)]
        counts["skill_categories"].add(_scalar(expected["category"], found.get("category")))
        counts["skill_assertions"].add(_scalar(expected["assertion"], found.get("assertion")))

    language_counts, matched = _set(
        [lang["name"] for lang in gold["languages"]], [lang["name"] for lang in pred["languages"]]
    )
    counts["languages"].add(language_counts)
    gold_levels = {norm(lang["name"]): lang["cefr"] for lang in gold["languages"]}
    pred_levels = {norm(lang["name"]): lang.get("cefr") for lang in pred["languages"]}
    for name, _ in matched:
        counts["languages"].add(_scalar(gold_levels[norm(name)], pred_levels[norm(name)]))

    remaining_certs = list(pred["certifications"])
    for expected in gold["certifications"]:
        found = next(
            (c for c in remaining_certs if _title_match(expected["name"], c["name"])), None
        )
        if found is None:
            counts["certifications"].fn += 1
            continue
        remaining_certs.remove(found)
        counts["certifications"].tp += 1
        counts["certifications"].add(_scalar(expected["issuer"], found.get("issuer")))
    counts["certifications"].fp += len(remaining_certs)
    return counts


def overall(counts: dict[str, Counts]) -> Counts:
    total = Counts()
    for value in counts.values():
        total.add(value)
    return total


# ---------- adapters: both extractors -> the gold shape ----------


def from_llm(profile: CandidateProfile) -> dict[str, Any]:
    identity = profile.identity
    return {
        "identity": {
            **{f: getattr(identity, f) for f in IDENTITY_FIELDS + CONTACT_FIELDS},
            "presentation": identity.presentation,
        },
        "entries": {
            kind: [
                {
                    "subsection": e.subsection,
                    "title": e.title,
                    "organization": e.organization,
                    "location": e.location,
                    "start": e.dates.start if e.dates else None,
                    "end": e.dates.end if e.dates else None,
                    "is_current": bool(e.dates and e.dates.is_current),
                    "technologies": e.technologies,
                }
                for e in getattr(profile, kind)
            ]
            for kind in ("education", "experience", "projects", "associations")
        },
        "skills": [
            {"name": s.name, "category": s.category, "assertion": s.assertion}
            for s in profile.skills
        ],
        "languages": [{"name": lang.name, "cefr": lang.cefr} for lang in profile.languages],
        "certifications": [{"name": c.name, "issuer": c.issuer} for c in profile.certifications],
        "subsections": [
            [section.kind, sub.title] for section in profile.outline for sub in section.subsections
        ],
    }


def from_rules(profile: ResumeProfile) -> dict[str, Any]:
    """Map the rule-based profile (v3) onto the same shape for a fair baseline."""
    identity = profile.identity

    def value(fact: Any) -> str | None:
        return fact.value if fact else None

    contacts: dict[str, str] = {}
    for contact in profile.contacts:
        if contact.association == "candidate_contact":
            field = {"website": "portfolio"}.get(contact.kind, contact.kind)
            contacts.setdefault(field, contact.value)
    presentation = " ".join(f.value for f in identity.presentation) or None

    def entry(e: Any) -> dict[str, Any]:
        dates = parse_dates(" – ".join(d.value for d in e.dates)) if e.dates else None
        return {
            "subsection": None,
            "title": value(e.title),
            "organization": value(e.organization),
            "location": value(e.location),
            "start": dates.start if dates else None,
            "end": dates.end if dates else None,
            "is_current": bool(dates and dates.is_current),
            "technologies": [t.value for t in e.technologies],
        }

    return {
        "identity": {
            "full_name": value(identity.full_name),
            "headline": value(identity.headline),
            "location": value(identity.location),
            "target_role": None,
            **{f: contacts.get(f) for f in CONTACT_FIELDS},
            "presentation": presentation,
        },
        "entries": {
            kind: [entry(e) for e in getattr(profile, kind)]
            for kind in ("education", "experience", "projects", "associations")
        },
        "skills": [
            {"name": s.value, "category": None, "assertion": "claimed"} for s in profile.skills
        ],
        "languages": [{"name": lang.value, "cefr": None} for lang in profile.languages],
        "certifications": [{"name": c.value, "issuer": None} for c in profile.certifications],
        "subsections": [],
    }
