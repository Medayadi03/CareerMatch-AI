"""The CV cut into short passages for retrieval, each with its path and source lines.

Finer than the ATS items: one passage per bullet, so the evidence shown is the sentence
that proves the skill, not the whole experience. Read from the verified /cv/extract
result, never re-extracted.
"""

from dataclasses import dataclass

from app.extraction.models import CandidateProfile

PRACTICE = frozenset({"expérience", "projets", "associations"})


@dataclass(frozen=True)
class Passage:
    ref: str
    section: str
    label: str | None
    text: str
    line_ids: tuple[str, ...]
    # A written sentence (bullet, description, summary). False for lists of names (skills,
    # technologies line, title — organization, certification): name-vs-name cosine is
    # unreliable on bge-m3, so these passages can only match by their words.
    sentence: bool = True


def cv_passages(profile: CandidateProfile) -> list[Passage]:
    passages: list[Passage] = []
    identity = profile.identity
    for value in (identity.headline, identity.target_role, identity.presentation):
        if value:
            lines = tuple(identity.presentation_evidence or identity.evidence)
            passages.append(Passage("identity", "profil", None, value, lines))
    for index, line in enumerate(profile.summary):
        passages.append(Passage(f"summary[{index}]", "profil", None, line, ()))
    for section, key, entries in (
        ("formation", "education", profile.education),
        ("expérience", "experience", profile.experience),
        ("projets", "projects", profile.projects),
        ("associations", "associations", profile.associations),
    ):
        for index, entry in enumerate(entries):
            ref, lines, label = f"{key}[{index}]", tuple(entry.evidence), entry.title
            head = " — ".join(v for v in (entry.title, entry.organization) if v)
            if head:
                passages.append(Passage(ref, section, label, head, lines, sentence=False))
            if entry.description:
                passages.append(Passage(ref, section, label, entry.description, lines))
            for bullet in entry.highlights:
                passages.append(Passage(ref, section, label, bullet, lines))
            if entry.technologies:
                text = "Technologies : " + ", ".join(entry.technologies)
                passages.append(Passage(ref, section, label, text, lines, sentence=False))
    for index, skill in enumerate(profile.skills):
        passages.append(
            Passage(
                f"skills[{index}]",
                "compétences",
                skill.name,
                skill.name,
                tuple(skill.evidence),
                sentence=False,
            )
        )
    for index, cert in enumerate(profile.certifications):
        passages.append(
            Passage(
                f"certifications[{index}]",
                "certifications",
                cert.name,
                cert.name,
                tuple(cert.evidence),
                sentence=False,
            )  # fmt: skip
        )
    # Same text twice (title repeated in a bullet): kept once, first occurrence wins.
    seen: set[tuple[str, str]] = set()
    unique = []
    for passage in passages:
        identity_key = (passage.ref, passage.text.strip().casefold())
        if identity_key not in seen and passage.text.strip():
            seen.add(identity_key)
            unique.append(passage)
    return unique
