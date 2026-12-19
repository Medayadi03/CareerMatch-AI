"""The subject sheet (ADR-059): what an offer or a subject asks, classified once by the shared
extraction agents (reader, role agent, spaCy, review agent) and shown everywhere a verdict is
shown: offer search, company search, PDF subjects, captures, pasted text.

No model here. The sheet is a view of the extraction, checked by deterministic rules (a
second method, not a second model call):
- a contact (e-mail, link, phone) is never a mission, a technology or a profile item;
- an item is in one class only: a mission that only names a required skill goes away;
- 'A, B ou C' (one group) is one technology line, never three;
- duplicates (case, accents) and empty items are dropped, long items are clipped.
`checked` counts what the rules removed, so the page can say the sheet was verified.
"""

from __future__ import annotations

import re

from pydantic import BaseModel, Field

from app.extraction.grounding import norm
from app.offers.models import OfferProfile

MAX_ITEMS = 8
MAX_CHARACTERS = 180
CONTACT = re.compile(r"@|https?://|www\.|\.(?:com|org|net|tn|fr)\b|\+?\d[\d .-]{7,}\d")
TECHNICAL = {"technical", "domain"}
PROFILE = {"language", "soft_skill", "certification"}


class SubjectSheet(BaseModel):
    title: str | None = None
    missions: list[str] = Field(default_factory=list, description="What the intern will do")
    technologies: list[str] = Field(
        default_factory=list, description="Required (then wished) technologies and fields"
    )
    profile: list[str] = Field(
        default_factory=list, description="Degree, experience, languages, qualities"
    )
    deliverables: list[str] = Field(default_factory=list)
    conditions: list[str] = Field(default_factory=list, description="Duration, place, mode")
    checked: int = Field(default=0, description="Items removed by the deterministic check")


def _clip(text: str) -> str:
    text = " ".join(text.split()).strip(" -•·;,")
    return text if len(text) <= MAX_CHARACTERS else text[: MAX_CHARACTERS - 1].rstrip() + "…"


class _Bucket:
    def __init__(self, seen: set[str]) -> None:
        self.items: list[str] = []
        self.dropped = 0
        self._seen = seen

    def add(self, text: str | None, forbidden: frozenset[str] = frozenset()) -> None:
        if not text or not text.strip():
            return
        item, key = _clip(text), norm(text)
        if CONTACT.search(item) or key in self._seen or key in forbidden:
            self.dropped += 1
            return
        self._seen.add(key)
        if len(self.items) < MAX_ITEMS:
            self.items.append(item)


def sheet_of(profile: OfferProfile) -> SubjectSheet:
    seen: set[str] = set()
    technologies, missions, people = _Bucket(seen), _Bucket(seen), _Bucket(seen)
    deliverables, conditions = _Bucket(seen), _Bucket(seen)
    grouped: dict[str, list[str]] = {}
    ordered = sorted(
        (r for r in profile.requirements if r.category in TECHNICAL),
        key=lambda r: {"mandatory": 0, "optional": 1, "mentioned": 2}[r.strength],
    )
    for requirement in ordered:
        if requirement.strength == "mentioned":
            continue
        if requirement.group:
            members = grouped.setdefault(requirement.group, [])
            if members:
                members.append(requirement.name)
                continue
            members.append(requirement.name)
        technologies.add(requirement.name)
    if grouped:  # 'React ou Angular ou Vue' on the line of its first option
        first = {members[0]: " ou ".join(members) for members in grouped.values()}
        technologies.items = [first.get(item, item) for item in technologies.items]
    names = frozenset(norm(r.name) for r in profile.requirements)
    for mission in profile.responsibilities:
        missions.add(mission, forbidden=names)  # a bare skill name is not a mission
    people.add(profile.education)
    people.add(profile.experience)
    for requirement in profile.requirements:
        if requirement.category in PROFILE and requirement.strength != "mentioned":
            level = f" ({requirement.level})" if requirement.level else ""
            people.add(f"{requirement.name}{level}")
    for item in profile.deliverables:
        deliverables.add(item)
    for condition in (profile.duration, profile.work_mode, profile.location, *profile.constraints):
        conditions.add(condition)
    buckets = (technologies, missions, people, deliverables, conditions)
    return SubjectSheet(
        title=profile.title,
        missions=missions.items,
        technologies=technologies.items,
        profile=people.items,
        deliverables=deliverables.items,
        conditions=conditions.items,
        checked=sum(b.dropped for b in buckets),
    )
