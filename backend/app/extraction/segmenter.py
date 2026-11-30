"""Split the reading-ordered lines into sections. Deterministic, no model call.

Rules are reliable for *where a section starts* (known headings, typography); they are
weak for *what is inside it*, which is delegated to section-level LLM drafting.
"""

import re

from pydantic import BaseModel

from app.documents.layout import DocumentLayout, LayoutLine
from app.documents.structured import HEADINGS, normalize_heading
from app.extraction.models import SectionKind

EXTRA_HEADINGS: dict[str, SectionKind] = {
    "projets academiques et personnels": "projects",
    "realisations": "projects",
    "experiences": "experience",
    "stages et experiences": "experience",
    "competences techniques et outils": "skills",
    "hard skills": "skills",
    "soft skills": "skills",
    "certificats et formations": "certifications",
    "certifications et formations": "certifications",
    "formations complementaires": "certifications",
    "activites parascolaires": "associations",
    "activites extra-professionnelles": "associations",
    "extracurricular activities": "associations",
    "leadership": "associations",
    "hobbies": "interests",
    "objectif": "summary",
    "objectif professionnel": "summary",
    "career objective": "summary",
    "contact": "contact",
}


def heading_kind(text: str) -> SectionKind | None:
    key = normalize_heading(text.strip().strip(":").strip())
    key = re.sub(r"^[^\w]+|[^\w]+$", "", key)
    if key in EXTRA_HEADINGS:
        return EXTRA_HEADINGS[key]
    mapped = HEADINGS.get(key)
    if mapped is None or mapped in {"identity", "unclassified"}:
        return None
    return mapped  # type: ignore[return-value]


class Section(BaseModel):
    index: int
    kind: SectionKind
    heading: str | None
    heading_line_ids: list[str]
    lines: list[LayoutLine]
    heading_font_size: float = 0
    # Lines kept inside the section that title a group of items ('Projets personnels').
    subheading_line_ids: list[str] = []


def _looks_like_unknown_heading(line: LayoutLine, body_size: float) -> bool:
    text = line.text.strip()
    letters = [c for c in text if c.isalpha()]
    if not letters or len(text.split()) > 5 or len(text) > 50:
        return False
    if re.search(r"\d|[:|@/•]|[.,;]$", text):
        return False
    upper = sum(c.isupper() for c in letters) / len(letters) > 0.9 and len(letters) >= 4
    large = body_size > 0 and line.font_size >= body_size * 1.25
    return upper or large


def segment(layout: DocumentLayout) -> list[Section]:
    sections: list[Section] = []
    current = Section(index=0, kind="header", heading=None, heading_line_ids=[], lines=[])
    for page in layout.pages:
        for line in page.lines:
            text = line.text.strip()
            label, separator, remainder = text.partition(":")
            kind = heading_kind(text if not separator else label)
            inline_content = bool(separator and remainder.strip())
            # "Technologies: x" inside an entry (or an unknown section that may hold entries),
            # or "Skills: x" inside skills, is a labelled detail line, not a new section.
            # Inside a real section, 'Label: content' is a labelled detail line: e.g. the
            # skill group 'Languages: Java, Go' is not the spoken-languages section
            # (measured: cv03 lost all 10 skills). Only compact CVs that start with
            # 'Skills: ...' right after the header open a section this way.
            if (
                kind
                and inline_content
                and (
                    current.kind not in {"header", "contact", "summary"}
                    or normalize_heading(label) == "technologies"
                )
            ):
                kind = None
            # In the header, the name and title are typographically loud: only consider
            # an unknown heading once some header content exists.
            if (
                kind is None
                and (current.kind != "header" or len(current.lines) >= 2)
                and _looks_like_unknown_heading(line, page.body_font_size)
            ):
                kind = "unknown"
            # Same-family heading in a smaller font than the section title, e.g.
            # PROJETS > 'Projets académiques': a sub-section, not a new section.
            if (
                kind is not None
                and kind == current.kind
                and not inline_content
                and current.heading_font_size > 0
                and line.font_size < current.heading_font_size - 0.5
            ):
                current.subheading_line_ids.append(line.id)
                kind = None
            if kind is None:
                current.lines.append(line)
                continue
            if current.lines or current.heading:
                sections.append(current)
            current = Section(
                index=len(sections),
                kind=kind,
                heading=(label if inline_content else text).strip(),
                heading_line_ids=[] if inline_content else [line.id],
                lines=[line] if inline_content else [],
                heading_font_size=0 if inline_content else line.font_size,
            )
    if current.lines or current.heading:
        sections.append(current)
    return sections
