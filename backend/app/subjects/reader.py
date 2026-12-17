"""PDF layout -> outline (every title) -> internship subjects. Deterministic, no model call.

1. Titles: a line is a title when it is clearly larger than the body text, bold and short,
   in capitals, labelled like a subject ('Sujet 3 :', 'PFE-12 –', 'Projet n°2'), or an offer
   section name ('Missions', 'Profil recherché', app/offers/sections.py).
2. Each title gets a role: 'sujet' (it starts a subject), 'rubrique' (a section inside a
   subject) or 'titre' (company presentation, contacts, any other title).
3. Subjects are cut at the labelled titles; without labels, at the title level that splits the
   document into the most subject-like parts. A part is subject-like when it reads like an
   offer: at least two offer sections or cues (missions, skills, profile, internship words,
   known technologies). A document with no subject cut but an offer-like text is one subject.

Heuristics, written in the result's `warnings` when they decide alone; the PDF stays the
reference (page of each subject). The text is untrusted data: never an instruction.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from statistics import median

from app.documents.layout import DocumentLayout, LayoutLine
from app.extraction.grounding import norm
from app.matching.matcher import TEXT_PATTERNS
from app.offers.sections import heading_kind, inline_kind
from app.subjects.models import DocumentKind, Heading, HeadingRole

MAX_SUBJECTS = 80
MAX_OUTLINE = 300
MIN_SUBJECT_CHARACTERS = 120
LARGER = 1.18  # a title is at least 18 % larger than the body text
BARE_LABEL_WORDS = 3  # 'Sujet 3', 'PFE-12': the title is on the next line

_LABEL = re.compile(
    r"^(?:sujet|projet|pfe|stage(?: pfe)?|theme|ref(?:erence)?|offre|topic|subject|internship"
    r"|project)\s*(?:de fin d'?\s*etudes\s*)?(?:n\s*[°ºo]\s*\.?\s*)?(?:\d|[#:\-_.(])"
)
_CODE = re.compile(r"^[A-Z]{1,6}[-_ ]?\d{1,4}\s*[:\-–—.)]")
_BULLET = re.compile(r"^\s*[•·▪●◦*>✓✔➢➤→-]\s+")
_INTERNSHIP = re.compile(r"\b(?:stage|stagiaire|pfe|internship|intern|fin d'etudes)\b")
# Offer sections that make a part read like a subject (company/header sections do not).
_SUBJECT_KINDS = {"responsibilities", "deliverables", "requirements", "preferred"}


@dataclass
class Line:
    line: LayoutLine
    heading: Heading | None = None


@dataclass
class Part:
    heading: Heading | None
    lines: list[LayoutLine] = field(default_factory=list)

    @property
    def text(self) -> str:
        return "\n".join(line.text for line in self.lines)


@dataclass
class Reading:
    kind: DocumentKind
    outline: list[Heading]
    subjects: list[tuple[str, int, str]]  # title, page, text
    warnings: list[str]


def _body_size(lines: Sequence[LayoutLine]) -> float:
    sizes = [round(line.font_size, 1) for line in lines if line.font_size > 0]
    return median(sizes) if sizes else 0.0


def is_label(text: str) -> bool:
    """'Sujet 3 : ...', 'PFE n°12', 'Projet 2 –', 'AI-04 :': a title that starts a subject."""
    stripped = _BULLET.sub("", text).strip()
    return bool(_LABEL.match(norm(stripped)) or _CODE.match(stripped))


def _role(text: str) -> HeadingRole:
    if is_label(text):
        return "sujet"
    return "rubrique" if heading_kind(text) is not None else "titre"


def _is_title(line: LayoutLine, body: float) -> bool:
    text = line.text.strip()
    words = text.split()
    if not words or len(text) > 160 or len(words) > 18 or text.endswith((",", ";")):
        return False
    if is_label(text) or heading_kind(text) is not None:
        return True
    if _BULLET.match(text):
        return False
    if body and line.font_size >= body * LARGER:
        return True
    letters = [c for c in text if c.isalpha()]
    capitals = len(letters) >= 4 and sum(c.isupper() for c in letters) / len(letters) > 0.9
    short = len(words) <= 12 and not text.endswith(".")
    return short and (line.bold or capitals)


def _merge_titles(lines: list[Line]) -> list[Line]:
    """A title written on two lines (same size and weight, right below) is one title."""
    merged: list[Line] = []
    for item in lines:
        previous = merged[-1] if merged else None
        if (
            previous is not None
            and previous.heading is not None
            and item.heading is not None
            and item.line.exact_geometry
            and previous.line.page == item.line.page
            and item.heading.role == "titre"
            and previous.heading.role != "rubrique"
            and not previous.heading.text.endswith(":")
            and round(previous.line.font_size, 1) == round(item.line.font_size, 1)
            and previous.line.bold == item.line.bold
            and item.line.bbox[1] - previous.line.bbox[3]
            < 0.8 * (item.line.bbox[3] - item.line.bbox[1])
        ):
            text = f"{previous.heading.text} {item.heading.text}"[:300]
            previous.heading = previous.heading.model_copy(update={"text": text})
            previous.line = previous.line.model_copy(update={"text": text})
            continue
        merged.append(item)
    return merged


def outline(layout: DocumentLayout) -> list[Line]:
    """Every line in reading order, titles marked with their level and role."""
    lines = [line for page in layout.pages for line in page.lines if line.text.strip()]
    body = _body_size(lines)
    titled = [line for line in lines if _is_title(line, body)]
    sizes = sorted(
        {round(line.font_size, 1) for line in titled if line.font_size > 0}, reverse=True
    )
    marked: list[Line] = []
    for line in lines:
        if line not in titled:
            marked.append(Line(line))
            continue
        size = round(line.font_size, 1)
        level = (
            min(4, sizes.index(size) + 1) if size in sizes else (2 if is_label(line.text) else 3)
        )
        text = line.text.strip()[:300]
        heading = Heading(text=text, page=line.page, level=level, role=_role(text))
        marked.append(Line(line, heading))
    return _merge_titles(marked)


def cues(lines: Sequence[LayoutLine]) -> int:
    """How much a part reads like an internship subject (0: not at all)."""
    kinds = {heading_kind(line.text) or inline_kind(line) for line in lines}
    text = norm(" ".join(line.text for line in lines))
    tools = {name for pattern, name in TEXT_PATTERNS if pattern.search(text)}
    return (
        len(kinds & _SUBJECT_KINDS)
        + (1 if len(tools) >= 2 else 0)
        + (1 if _INTERNSHIP.search(text) else 0)
    )


def _cut(lines: list[Line], starts: list[int]) -> list[Part]:
    """Parts from each start to the next start, or to a 'titre' as large (another chapter:
    contacts, the next company...)."""
    parts: list[Part] = []
    for number, start in enumerate(starts):
        end = starts[number + 1] if number + 1 < len(starts) else len(lines)
        head = lines[start].heading
        part = Part(head)
        for item in lines[start:end]:
            chapter = item.heading
            if (
                item is not lines[start]
                and chapter is not None
                and head is not None
                and chapter.role == "titre"
                and chapter.level <= head.level
            ):
                break
            part.lines.append(item.line)
        parts.append(part)
    return parts


def _subject_like(part: Part, labelled: bool) -> bool:
    if len(part.text) < MIN_SUBJECT_CHARACTERS:
        return False
    return cues(part.lines) >= (1 if labelled else 2)


def _title(part: Part, lines: list[Line]) -> str:
    """The title; a bare label ('Sujet 3') takes the next line as its name."""
    head = part.heading.text if part.heading else part.lines[0].text
    if len(head.split()) <= BARE_LABEL_WORDS and len(part.lines) > 1:
        following = part.lines[1].text.strip()
        if len(following.split()) <= 20:
            return f"{head.rstrip(' :–-')} — {following}"[:300]
    return head[:300]


def read_subjects(layout: DocumentLayout, max_characters: int = 20_000) -> Reading:
    lines = outline(layout)
    headings = [item.heading for item in lines if item.heading is not None]
    warnings: list[str] = []
    labelled = [i for i, item in enumerate(lines) if item.heading and item.heading.role == "sujet"]
    parts: list[Part] = []
    if labelled:
        parts = [p for p in _cut(lines, labelled) if _subject_like(p, labelled=True)]
    if not parts:
        # No labels: the title level that cuts the most subject-like parts.
        best: list[Part] = []
        levels = sorted({h.level for h in headings if h.role == "titre"})
        for level in levels:
            starts = [
                i
                for i, item in enumerate(lines)
                if item.heading and item.heading.role == "titre" and item.heading.level == level
            ]
            found = [p for p in _cut(lines, starts) if _subject_like(p, labelled=False)]
            if len(found) >= 2 and len(found) > len(best):
                best = found
        parts = best
        if parts:
            warnings.append("subjects_cut_by_title_size")
    if not parts:
        whole = Part(None, [item.line for item in lines])
        if lines and _subject_like(whole, labelled=False):
            first = next((h for h in headings if h.role != "rubrique"), None)
            parts = [Part(first, whole.lines)]
            warnings.append("whole_document_is_one_subject")
    if len(parts) > MAX_SUBJECTS:
        parts = parts[:MAX_SUBJECTS]
        warnings.append("too_many_subjects")
    subjects = []
    for part in parts:
        text = part.text
        if len(text) > max_characters:
            text = text[:max_characters].rsplit("\n", 1)[0]
            warnings.append("subject_text_truncated")
        subjects.append((_title(part, lines), part.lines[0].page, text))
    kind: DocumentKind = "catalogue" if len(subjects) >= 2 else "sujet" if subjects else "autre"
    if len(headings) > MAX_OUTLINE:
        warnings.append("outline_truncated")
    return Reading(kind, headings[:MAX_OUTLINE], subjects, list(dict.fromkeys(warnings)))
