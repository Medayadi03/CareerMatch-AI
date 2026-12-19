"""PDF layout -> structure (every title, its excerpt) -> internship subjects. Deterministic;
a local model is consulted only when the rules hesitate, and only to point at lines.

1. Page furniture (running headers, footers, page numbers) is set aside and wrapped lines
   are joined by the shared reader (app/documents/reading.py), so a
   subject that goes on to the next page stays one piece.
2. Titles: a line is a title when it is clearly larger than the body text, bold and short,
   in capitals, labelled like a subject ('Sujet 3 :', 'PFE-12 –', 'Intitulé :'), a domain
   ('Domaine : IA', 'Pôle Data') or an offer section name ('Missions', 'Profil recherché').
3. Each title gets a role: 'sujet' (starts a subject), 'domaine' (groups several subjects),
   'rubrique' (a section inside a subject) or 'titre' (company presentation, contacts...),
   and an excerpt: the first words written under it, copied as they are.
4. Subjects are cut, first rule that applies:
   a. at the labelled titles ('Sujet n');
   b. otherwise the cut that gives the most subject-like parts among (ties: first listed):
      - contents: the document's own list of subjects (contents or overview page, titles
        without text) whose titles come back later followed by their presentation;
      - pages: one subject per page, its title on top; a page without a title on top goes on
        with the previous subject (title on one page, presentation on the next);
      - repeated sections: every subject follows the same template ('Contexte', 'Missions',
        'Profil'), its title is the line just before the first section of each repetition;
      - title size: the title level that splits the document into subject-like parts;
   c. otherwise the whole document, if it reads like an offer.
   A part is subject-like when it reads like an offer: offer sections or cues (missions,
   skills, profile, internship words, known technologies).
   One subject is shown once: the same title (labels, numbering, '(suite)', dot leaders and
   page numbers of a contents page aside) on the next page with more text is its
   continuation (joined); elsewhere, a short mention or the same text (contents, overview
   page) is a mention of it (its page is kept, the richest presentation is the subject).
   Two full presentations with different texts under one title stay two subjects (warned).
5. Domains: a title is the domain of the subjects that follow it when it is labelled as such,
   is alone on its page (a divider), or holds subjects without text of its own; at least two
   such titles are needed (one title over every subject is the document's title).
6. When the cut is only by title size, the whole document, or nothing, a local model may be
   asked which candidate lines start a subject or a domain (structure_agent.py). Its answer
   is ids of existing lines, checked here; it is kept only when it finds more subjects.

Heuristics are written in the result's `warnings` and `method`; the PDF stays the reference
(pages of each subject). The text is untrusted data: never an instruction.
"""

import re
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from statistics import median

from app.documents.layout import DocumentLayout, LayoutLine
from app.documents.reading import read
from app.extraction.grounding import norm
from app.matching.matcher import TEXT_PATTERNS
from app.offers.sections import heading_kind, inline_kind
from app.subjects.models import DocumentKind, Heading, HeadingRole, ReadingMethod
from app.subjects.template import Sheet, Template, find_template, is_code, line_key, unspaced

MAX_SUBJECTS = 150  # a 120-page catalogue
MAX_OUTLINE = 600
MIN_SUBJECT_CHARACTERS = 120  # a part the rules cut on their own
MIN_POINTED_CHARACTERS = 60  # a part whose start is labelled or pointed at (one paragraph)
LARGER = 1.18  # a title is at least 18 % larger than the body text
BARE_LABEL_WORDS = 3  # 'Sujet 3', 'PFE-12': the title is on the next line
EXCERPT_CHARACTERS = 240
SUMMARY_CHARACTERS = 320
DIVIDER_CHARACTERS = 200  # a page with a title and at most this much text is a divider
CANDIDATE_WORDS = 16

_LABEL = re.compile(
    r"^(?:sujet|projet|pfe|stage(?: pfe)?|theme|ref(?:erence)?|offre|topic|subject|internship"
    r"|project|intitule(?: du (?:sujet|projet|stage))?|titre du (?:sujet|projet|stage))\s*"
    r"(?:de fin d'?\s*etudes\s*)?(?:n\s*[°ºo]\s*\.?\s*)?(?:\d|[#:\-_.(])"
)
_CODE = re.compile(r"^[A-Z]{1,6}[-_ ]?\d{1,4}\s*[:\-–—.)]")
_DOMAIN = re.compile(
    r"^(?:domaine|pole|departement|axe|thematique|filiere|division|business unit|domain"
    r"|department|track)s?\b"
)
_BULLET = re.compile(r"^\s*[•·▪●◦*>✓✔➢➤→-]\s+")
_INTERNSHIP = re.compile(r"\b(?:stage|stagiaire|pfe|internship|intern|fin d'etudes)\b")
# Offer sections that make a part read like a subject (company/header sections do not).
_SUBJECT_KINDS = {"responsibilities", "deliverables", "requirements", "preferred"}
# Sections of a subject sheet that offers do not use ('Contexte', 'Objectifs'...).
_SHEET: dict[str, str] = {
    **dict.fromkeys(
        ["description", "description du sujet", "description du projet", "contexte",
         "contexte du projet", "contexte du sujet", "context", "problematique", "presentation",
         "presentation du sujet", "presentation du projet", "objectif", "objectifs",
         "objectifs du projet", "objectives", "goals", "resume", "abstract", "summary"],
        "sheet",
    ),
    **dict.fromkeys(
        ["travail demande", "travail a faire", "taches", "taches a realiser", "travaux",
         "fonctionnalites", "tasks", "work to do"],
        "responsibilities",
    ),
    **dict.fromkeys(
        ["environnement technique", "technologies", "technologies utilisees", "outils",
         "outils et technologies", "stack technique", "mots cles", "mots-cles", "keywords",
         "technical environment", "tools"],
        "requirements",
    ),
    **dict.fromkeys(
        ["encadrant", "encadrants", "encadrement", "duree", "nombre de stagiaires",
         "lieu", "periode", "supervisor", "duration"],
        "sheet",
    ),
}  # fmt: skip


@dataclass(eq=False)
class Line:
    line: LayoutLine
    heading: Heading | None = None
    large: bool = False  # clearly larger than the body text


@dataclass
class Part:
    heading: Heading | None
    lines: list[LayoutLine] = field(default_factory=list)

    @property
    def text(self) -> str:
        return "\n".join(line.text for line in self.lines)


@dataclass
class Found:
    title: str
    page: int
    last_page: int
    text: str
    section: str | None = None
    summary: str = ""
    mentions: list[int] = field(default_factory=list)  # other pages that cite it


@dataclass
class Reading:
    kind: DocumentKind
    outline: list[Heading]
    subjects: list[Found]
    warnings: list[str]
    method: ReadingMethod = "none"


@dataclass(frozen=True)
class Candidate:
    """A line the structure agent may point at: a title, or a short line that could be one."""

    id: int
    page: int
    text: str
    size: float  # font size relative to the body text
    bold: bool
    role: HeadingRole | None  # what the rules say, None: not a title for them
    own: int  # characters of text it has before the next candidate (0: another title follows)
    after: str  # the start of that text


# Lines that start a subject, lines that are a domain; both are ids of candidates.
StructureAgent = Callable[[list[Candidate]], tuple[set[int], set[int]] | None]


def section_kind(text: str) -> str | None:
    """'Missions' -> responsibilities, 'Contexte' -> sheet; None: not a section name."""
    known = heading_kind(text)
    if known is not None:
        return known
    key = re.sub(r"^[^\w]+|[^\w']+$", "", norm(_BULLET.sub("", text)).rstrip(" :").strip())
    return _SHEET.get(key)


def _inline_section(line: LayoutLine) -> str | None:
    """'Description : une API...' -> sheet; 'Compétences : Python' -> requirements."""
    label, separator, rest = line.text.partition(":")
    if not separator or not rest.strip() or len(label.split()) > 5:
        return None
    return inline_kind(line) or section_kind(label)


def _body_size(lines: Sequence[LayoutLine]) -> float:
    sizes = [round(line.font_size, 1) for line in lines if line.font_size > 0]
    return median(sizes) if sizes else 0.0


def is_label(text: str) -> bool:
    """'Sujet 3 : ...', 'PFE n°12', 'Intitulé : ...', 'AI-04 :': a title that starts a subject."""
    stripped = _BULLET.sub("", text).strip()
    return bool(_LABEL.match(norm(stripped)) or _CODE.match(stripped))


def is_domain_label(text: str) -> bool:
    """'Domaine : Intelligence artificielle', 'Pôle Data', 'Département R&D'."""
    return bool(_DOMAIN.match(norm(_BULLET.sub("", text).strip())))


def _role(text: str) -> HeadingRole:
    if is_label(text):
        return "sujet"
    if section_kind(text) is not None:
        return "rubrique"
    return "domaine" if is_domain_label(text) else "titre"


def _is_title(line: LayoutLine, body: float) -> bool:
    text = line.text.strip()
    words = text.split()
    if not words or len(text) > 160 or len(words) > 18 or text.endswith((",", ";")):
        return False
    if is_label(text) or section_kind(text) is not None:
        return True
    if _BULLET.match(text):
        return False
    if body and line.font_size >= body * LARGER:
        return True
    letters = [c for c in text if c.isalpha()]
    capitals = len(letters) >= 4 and sum(c.isupper() for c in letters) / len(letters) > 0.9
    short = len(words) <= 12 and not text.endswith(".")
    return short and (line.bold or capitals)


WRAPPED = 0.6  # a title line that wraps fills at least 60 % of the page's text width


def _merge_titles(lines: list[Line]) -> list[Line]:
    """A title written on two lines (same size and weight, right below, the first line
    filling the width) is one title. A short title right above another one is not wrapped:
    'Data et IA' over 'Prévision des ventes' is a domain and its first subject."""
    edges: dict[int, tuple[float, float]] = {}
    for item in lines:
        left, right = edges.get(item.line.page, (item.line.bbox[0], item.line.bbox[2]))
        edges[item.line.page] = (min(left, item.line.bbox[0]), max(right, item.line.bbox[2]))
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
            and previous.heading.role not in ("rubrique", "domaine")
            and not previous.heading.text.endswith(":")
            and round(previous.line.font_size, 1) == round(item.line.font_size, 1)
            and previous.line.bold == item.line.bold
            and item.line.bbox[1] - previous.line.bbox[3]
            < 0.8 * (item.line.bbox[3] - item.line.bbox[1])
            and _fills(previous.line, edges[previous.line.page])
        ):
            text = f"{previous.heading.text} {item.heading.text}"[:300]
            previous.heading = previous.heading.model_copy(update={"text": text})
            previous.line = previous.line.model_copy(update={"text": text})
            continue
        merged.append(item)
    return merged


def _fills(line: LayoutLine, edges: tuple[float, float]) -> bool:
    left, right = edges
    return line.bbox[2] >= left + WRAPPED * (right - left)


SAME_LEVEL = 0.92  # title sizes within 8 % are one level (OCR sizes vary from line to line)


def _levels(sizes: Iterable[float]) -> dict[float, int]:
    """Title size -> level (1: largest), nearby sizes grouped, 4 levels at most."""
    levels: dict[float, int] = {}
    level, top = 0, 0.0
    for size in sorted({round(s, 1) for s in sizes if s > 0}, reverse=True):
        if not level or size < top * SAME_LEVEL:
            level, top = level + 1, size
        levels[size] = min(4, level)
    return levels


def _clip(text: str, limit: int) -> str:
    """Copied text, cut at a word boundary: never reworded."""
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    return text[:limit].rsplit(" ", 1)[0].rstrip(" ,;:") + " …"


def _content(layout: DocumentLayout) -> list[LayoutLine]:
    """Every line in reading order through the shared reader (ADR-054): page furniture set
    aside (subject labels and section headings are kept), lines cut by the layout or by a
    page break joined again."""
    lines = [line for page in layout.pages for line in page.lines if line.text.strip()]
    return read(lines, heading=_protected).lines


def _protected(text: str) -> bool:
    return is_label(text) or heading_kind(text) is not None or section_kind(text) is not None


def outline(layout: DocumentLayout) -> list[Line]:
    """Every line in reading order, titles marked with their level, role and excerpt."""
    lines = _content(layout)
    body = _body_size(lines)
    titled = {id(line) for line in lines if _is_title(line, body)}
    levels = _levels(line.font_size for line in lines if id(line) in titled)
    marked: list[Line] = []
    for line in lines:
        large = bool(body) and line.font_size >= body * LARGER
        if id(line) not in titled:
            marked.append(Line(line, large=large))
            continue
        level = levels.get(round(line.font_size, 1)) or (2 if is_label(line.text) else 3)
        text = line.text.strip()[:300]
        heading = Heading(text=text, page=line.page, level=level, role=_role(text))
        marked.append(Line(line, heading, large))
    merged = _merge_titles(marked)
    for i in range(len(merged)):
        _excerpt(merged, i)
    return merged


def _excerpt(lines: list[Line], i: int) -> None:
    """The first words written under the title at `i`, copied (no rewording)."""
    heading = lines[i].heading
    if heading is None:
        return
    words: list[str] = []
    for following in lines[i + 1 :]:
        if following.heading is not None or sum(map(len, words)) > EXCERPT_CHARACTERS:
            break
        words.append(following.line.text)
    excerpt = _clip(" ".join(words), EXCERPT_CHARACTERS)
    lines[i].heading = heading.model_copy(update={"excerpt": excerpt})


def cues(lines: Sequence[LayoutLine]) -> int:
    """How much a part reads like an internship subject (0: not at all)."""
    kinds = {section_kind(line.text) or _inline_section(line) for line in lines}
    text = norm(" ".join(line.text for line in lines))
    tools = {name for pattern, name in TEXT_PATTERNS if pattern.search(text)}
    return (
        len(kinds & _SUBJECT_KINDS)
        + (1 if len(tools) >= 2 else 0)
        + (1 if _INTERNSHIP.search(text) else 0)
    )


ATTRIBUTE_LINES = 3  # 'Domaine : IA' in the first lines of a subject is its own field


def _ends_part(item: Line, head: Heading | None, position: int, same_level: bool) -> bool:
    """Another chapter as large as the subject's title (contacts, the next company; only a
    larger one when `same_level` is False), or a domain title: large, or written after the
    subject's first lines."""
    chapter = item.heading
    if chapter is None or head is None:
        return False
    if chapter.role == "domaine":
        return item.large or position > ATTRIBUTE_LINES
    if chapter.role != "titre":
        return False
    return chapter.level <= head.level if same_level else chapter.level < head.level


def _cut(lines: list[Line], starts: list[int], same_level: bool = True) -> list[Part]:
    """Parts from each start to the next start, or to a title as large that is not a
    subject (another chapter: contacts, the next domain...). One subject per page:
    `same_level` False, a same-size sub-title inside the page does not end it."""
    parts: list[Part] = []
    for number, start in enumerate(starts):
        end = starts[number + 1] if number + 1 < len(starts) else len(lines)
        head = lines[start].heading
        part = Part(head)
        for position, item in enumerate(lines[start:end]):
            if position and _ends_part(item, head, position, same_level):
                break
            part.lines.append(item.line)
        parts.append(part)
    return parts


def _subject_like(part: Part, labelled: bool) -> bool:
    if len(part.text) < (MIN_POINTED_CHARACTERS if labelled else MIN_SUBJECT_CHARACTERS):
        return False
    return cues(part.lines) >= (1 if labelled else 2)


def _starts(lines: list[Line], keep: Callable[[Line], bool]) -> list[int]:
    return [i for i, item in enumerate(lines) if keep(item)]


def _by_repeated_sections(lines: list[Line]) -> list[int]:
    """Each subject follows the same template: its title is the short line right before the
    first section ('Contexte') of each repetition. Best section by subject-like parts."""
    best: list[int] = []
    best_parts = 0
    kinds: dict[str, list[int]] = {}
    for i, item in enumerate(lines):
        if item.heading is not None and item.heading.role == "rubrique":
            kind = section_kind(item.line.text)
        else:
            kind = _inline_section(item.line) if item.heading is None else None
        if kind:
            kinds.setdefault(kind, []).append(i)
    for indexes in kinds.values():
        if len(indexes) < 2:
            continue
        starts = []
        for i in indexes:
            before = lines[i - 1] if i > 0 else None
            if before is None or (before.heading and before.heading.role == "rubrique"):
                continue
            if before.heading is None and _inline_section(before.line):
                continue
            text = before.line.text.strip()
            if len(text.split()) > CANDIDATE_WORDS or text.endswith((".", ",", ";")):
                continue
            if _BULLET.match(text):
                continue
            starts.append(i - 1)
        if len(starts) < 2:
            continue
        found = sum(_subject_like(p, labelled=True) for p in _cut(lines, starts))
        if found >= 2 and found > best_parts:
            best, best_parts = starts, found
    return best


def _by_contents(lines: list[Line]) -> list[int]:
    """Titles listed without text (a contents page) and written again later with their
    presentation: the later line starts the subject. Two listed titles at least."""
    starts = []
    for occurrences in _same_titles(candidates(lines)).values():
        listed = [c for c in occurrences if c.own == 0]
        presented = [c for c in occurrences if c.own > 0 and listed and c.id > listed[0].id]
        if presented:
            starts.append(presented[0].id)
    return sorted(starts) if len(starts) >= 2 else []


def _same_titles(pool: list[Candidate]) -> dict[str, list[Candidate]]:
    """Candidates by title key, for keys written at least twice."""
    groups: dict[str, list[Candidate]] = {}
    for candidate in pool:
        key = title_key(candidate.text)
        if len(key) >= MIN_KEY:
            groups.setdefault(key, []).append(candidate)
    return {key: group for key, group in groups.items() if len(group) >= 2}


def _by_pages(lines: list[Line]) -> list[int]:
    """One subject per page: the title on top of each page (not a section, not a domain)."""
    starts: list[int] = []
    page = 0
    for i, item in enumerate(lines):
        if item.line.page == page:
            continue
        page = item.line.page
        if item.heading is not None and item.heading.role in ("titre", "sujet"):
            starts.append(i)
    return starts


def _by_level(lines: list[Line], level: int) -> list[int]:
    return _starts(
        lines,
        lambda item: item.heading is not None
        and item.heading.role == "titre"
        and item.heading.level == level,
    )


def _as_subject(lines: list[Line], starts: list[int]) -> None:
    """The lines that start subjects become 'sujet' titles of the outline."""
    for i in starts:
        item = lines[i]
        if item.heading is None:
            text = item.line.text.strip()[:300]
            levels = [x.heading.level for x in lines if x.heading]
            item.heading = Heading(
                text=text, page=item.line.page, level=max(levels, default=3), role="sujet"
            )
            _excerpt(lines, i)
        if item.heading.role != "sujet":
            item.heading = item.heading.model_copy(update={"role": "sujet"})


def _subjects(
    lines: list[Line], starts: list[int], labelled: bool, same_level: bool = True
) -> list[tuple[int, Part]]:
    parts = _joined(list(zip(starts, _cut(lines, starts, same_level), strict=True)))
    return [(s, p) for s, p in parts if _subject_like(p, labelled)]


def _joined(parts: list[tuple[int, Part]]) -> list[tuple[int, Part]]:
    """A part whose title repeats the previous one on the next page and goes on with it
    ('(suite)', complementary sections) is joined before judging: each half alone may not
    read like a subject (measured 2026-12-17: the first half was dropped, the 'suite' kept)."""
    joined: list[tuple[int, Part]] = []
    for start, part in parts:
        if joined:
            first_start, first = joined[-1]
            key = title_key(_title(part))
            if (
                len(key) >= MIN_KEY
                and key == title_key(_title(first))
                and part.lines[0].page <= first.lines[-1].page + 1
                and _continues(first, part)
            ):
                joined[-1] = (first_start, Part(first.heading, first.lines + part.lines[1:]))
                continue
        joined.append((start, part))
    return joined


def _divider_pages(lines: list[Line]) -> set[int]:
    """Pages with one title and almost no text: a section divider."""
    text: dict[int, int] = {}
    titles: dict[int, int] = {}
    for item in lines:
        page = item.line.page
        if item.heading is not None and item.heading.role != "rubrique":
            titles[page] = titles.get(page, 0) + 1
        else:
            text[page] = text.get(page, 0) + len(item.line.text)
    return {p for p, n in titles.items() if n == 1 and text.get(p, 0) <= DIVIDER_CHARACTERS}


def _domains(lines: list[Line], starts: list[int]) -> set[int]:
    """Titles that group the subjects following them (see module docstring, step 5)."""
    chosen = set(starts)
    dividers = _divider_pages(lines)
    inside = _attributes(lines, starts)
    labelled: set[int] = set()
    found: set[int] = set()
    for i, item in enumerate(lines):
        head = item.heading
        if head is None or i in chosen or head.role in ("rubrique", "sujet") or i in inside:
            continue
        if head.role == "domaine":
            labelled.add(i)
            continue
        own = 0  # text written under the title before the next title
        holds = False
        for j in range(i + 1, len(lines)):
            other = lines[j].heading
            if other is None:
                own += len(lines[j].line.text)
                continue
            holds = j in chosen and other.level >= head.level
            break
        if holds and (own == 0 or item.line.page in dividers):
            found.add(i)
    return labelled | (found if len(found) >= 2 else set())


def _attributes(lines: list[Line], starts: list[int]) -> dict[int, int]:
    """'Domaine : IA' in the first lines of a subject: line -> the subject's start."""
    found: dict[int, int] = {}
    for start in starts:
        for j in range(start + 1, min(start + 1 + ATTRIBUTE_LINES, len(lines))):
            head, text = lines[j].heading, lines[j].line.text
            labelled = is_domain_label(text)  # a domain found by structure is never a field
            if head is not None and head.role == "domaine" and labelled and not lines[j].large:
                found[j] = start
            elif head is None and ":" in text and is_domain_label(text):
                found[j] = start  # 'Domaine : IA' written in the body font
    return found


def _value(text: str) -> str:
    """'Domaine : Intelligence artificielle' -> 'Intelligence artificielle'."""
    label, separator, rest = text.partition(":")
    return (rest if separator and rest.strip() else text).strip()[:300]


def _sections(lines: list[Line], starts: list[int], domains: set[int]) -> dict[int, str]:
    """The domain each subject is under, as written: its own field ('Domaine : IA' right
    under its title), else the domain title it follows."""
    chosen = set(starts)
    current: Heading | None = None
    under: dict[int, str] = {}
    own = {start: _value(lines[j].line.text) for j, start in _attributes(lines, starts).items()}
    for i, item in enumerate(lines):
        head = item.heading
        if head is None:
            continue
        if i in domains:
            current = head
        elif i in chosen:
            if current is not None:
                under[i] = _value(current.text)
        elif current is not None and head.role == "titre" and head.level <= current.level:
            current = None  # 'Contact', the next chapter: out of the domain
    return under | own


def _bare_label(text: str) -> bool:
    """'Sujet 3', 'PFE-12 :': a label whose name is on the next line."""
    return is_label(text) and len(text.split()) <= BARE_LABEL_WORDS


def _title(part: Part) -> str:
    """The title; a bare label ('Sujet 3') takes the next line as its name."""
    head = part.heading.text if part.heading else part.lines[0].text
    if _bare_label(head) and len(part.lines) > 1:
        following = part.lines[1].text.strip()
        if len(following.split()) <= 20:
            return f"{head.rstrip(' :–-')} — {following}"[:300]
    return head[:300]


def _summary(part: Part, lines: list[Line]) -> str:
    """The subject's presentation as written: the text after the title up to the first
    section that is not descriptive ('Missions', 'Compétences : ...'), copied."""
    titles = {id(item.line) for item in lines if item.heading is not None}
    rest = part.lines[1:]
    if part.heading and _bare_label(part.heading.text) and rest:
        rest = rest[1:]  # the bare label's name is already the title
    kept: list[str] = []
    for line in rest:
        kind = section_kind(line.text) if id(line) in titles else _inline_section(line)
        if kept and kind is not None and kind != "sheet":
            break
        if id(line) not in titles and not _BULLET.match(line.text):
            kept.append(line.text)
    if not kept:  # bullets only
        kept = [line.text for line in rest if id(line) not in titles]
    return _clip(" ".join(kept), SUMMARY_CHARACTERS)


_LEADER = re.compile(r"(?:\s*\.{2,}|\s*…)\s*\d{0,3}\s*$")  # 'Titre ........ 4'
_CONTINUED = re.compile(r"\(?\b(?:suite|cont(?:inued|\.)?|continuation)\b\)?\s*$")
_PREFIX = re.compile(
    r"^(?:(?:sujet|projet|pfe|stage|theme|offre|topic|subject|project|intitule)\b"
    r"[^:-]{0,25}[:-]\s*|\d{1,3}\s*[.)-]\s+)"
)
MIN_KEY = 8  # shorter keys ('Stage 2') are too generic to say two mentions are one subject
SAME_TEXT = 0.8  # word overlap from which two full texts are one subject repeated (a template
# shared by two different synthetic subjects measured 0.6)


def title_key(title: str) -> str:
    """'Sujet 3 - Assistant RAG (suite)', '3. Assistant RAG ...... 4' -> 'assistant rag'."""
    key = _CONTINUED.sub("", _LEADER.sub("", norm(title))).strip()
    key = _PREFIX.sub("", key)
    return re.sub(r"[^\w]+", " ", key).strip()


def _substance(part: Part, lines: list[Line]) -> int:
    """Characters of text beyond titles: a mention has little, a presentation has more."""
    titles = {id(item.line) for item in lines if item.heading is not None}
    return sum(len(line.text) for line in part.lines[1:] if id(line) not in titles)


def _words(part: Part) -> set[str]:
    return set(re.findall(r"\w{4,}", norm(part.text)))


def _kinds(part: Part) -> set[str]:
    found = {section_kind(line.text) or _inline_section(line) for line in part.lines}
    return {kind for kind in found if kind is not None}


def _continues(first: Part, second: Part) -> bool:
    """The same title on the next page goes on with the subject when it says so ('suite',
    'cont.') or when the two halves have no section in common (Contexte and Missions, then
    Compétences and Livrables). Each with its own full sheet: two subjects (homonyms)."""
    title = norm(_title(second))
    if _CONTINUED.search(_LEADER.sub("", title).strip()):
        return True
    before, after = _kinds(first), _kinds(second)
    return bool(before and after and not before & after)


def _cited(lines: list[Line], part: Part) -> set[int]:
    """Pages outside the subject where a short line carries its title."""
    key = title_key(_title(part))
    if len(key) < MIN_KEY:
        return set()
    inside = {id(line) for line in part.lines}
    own = range(part.lines[0].page, part.lines[-1].page + 1)
    return {
        item.line.page
        for item in lines
        if id(item.line) not in inside
        and item.line.page not in own
        and len(item.line.text.split()) <= CANDIDATE_WORDS + 4
        and title_key(item.line.text) == key
    }


def _demote(lines: list[Line], start: int) -> None:
    """A mention or a repeated title stays in the structure, no longer a subject start."""
    head = lines[start].heading
    if head is not None and head.role == "sujet":
        lines[start].heading = head.model_copy(update={"role": "titre"})


def _once(
    found: list[tuple[int, Part]], lines: list[Line]
) -> tuple[list[tuple[int, Part]], dict[int, list[int]], list[str]]:
    """Each subject once (see module docstring): continuations joined, mentions folded into
    the richest presentation, homonyms with different texts kept apart."""
    kept: list[tuple[int, Part]] = []
    keys: list[str] = []
    mentions: dict[int, list[int]] = {}
    warnings: list[str] = []
    for start, part in found:
        key = title_key(_title(part))
        same = [n for n, other in enumerate(keys) if other == key] if len(key) >= MIN_KEY else []
        if not same:
            kept.append((start, part))
            keys.append(key)
            continue
        n = same[-1]
        first_start, first = kept[n]
        rich_first, rich = _substance(first, lines), _substance(part, lines)
        next_page = part.lines[0].page <= first.lines[-1].page + 1
        if n == len(kept) - 1 and next_page and _continues(first, part):
            kept[n] = (first_start, Part(first.heading, first.lines + part.lines[1:]))
            _demote(lines, start)  # the title repeated on top of the next page
            warnings.append("subject_continued_on_next_page")
            continue
        a, b = _words(first), _words(part)
        overlap = len(a & b) / max(1, len(a | b))
        if min(rich_first, rich) >= MIN_SUBJECT_CHARACTERS and overlap < SAME_TEXT:
            kept.append((start, part))  # same title, two different subjects: both kept
            keys.append(key)
            warnings.append("same_title_different_subjects")
            continue
        if (cues(part.lines), rich) > (cues(first.lines), rich_first):
            moved = mentions.pop(first_start, [])
            mentions[start] = [*moved, first.lines[0].page]
            _demote(lines, first_start)
            kept[n] = (start, part)
        else:
            mentions.setdefault(first_start, []).append(part.lines[0].page)
            _demote(lines, start)
        warnings.append("subject_mentioned_more_than_once")
    return kept, {s: sorted(set(p)) for s, p in mentions.items()}, warnings


def candidates(lines: list[Line]) -> list[Candidate]:
    """Titles and short lines that could be titles, for the structure agent."""
    body = _body_size([item.line for item in lines]) or 1.0

    def could_be_title(item: Line) -> bool:
        text = item.line.text.strip()
        words = text.split()
        return item.heading is not None or (
            0 < len(words) <= CANDIDATE_WORDS
            and not text.endswith((".", ",", ";"))
            and not _BULLET.match(text)
        )

    chosen = [i for i, item in enumerate(lines) if could_be_title(item)]
    found: list[Candidate] = []
    for number, i in enumerate(chosen):
        item = lines[i]
        end = chosen[number + 1] if number + 1 < len(chosen) else len(lines)
        own = [x.line.text for x in lines[i + 1 : end]]
        found.append(
            Candidate(
                id=i,
                page=item.line.page,
                text=item.line.text.strip()[:120],
                size=round(item.line.font_size / body, 2) if item.line.font_size else 1.0,
                bold=item.line.bold,
                role=item.heading.role if item.heading else None,
                own=sum(map(len, own)),
                after=" ".join(own)[:80],
            )
        )
    return found


def _settle(starts: set[int], pool: list[Candidate]) -> list[int]:
    """A start with no text of its own, right before another title that is not a section,
    is a header over the subject ('Propositions de stage' above the first subject title,
    measured 2026-12-17 on qwen3:4b): the subject starts at that next title."""
    following = {a.id: b for a, b in zip(pool, pool[1:], strict=False)}
    by_id = {c.id: c for c in pool}
    presented = {  # a listed title (no text) -> the same title written with its presentation
        c.id: next((o.id for o in group if o.own > 0 and o.id > c.id), None)
        for group in _same_titles(pool).values()
        for c in group
        if c.own == 0
    }
    settled: set[int] = set()
    for i in starts:
        nxt = following.get(i)
        later = presented.get(i)
        if later is not None:
            i = later  # the agent pointed at the contents line (measured on qwen3:4b)
        elif by_id[i].own == 0 and nxt is not None and nxt.role != "rubrique":
            i = nxt.id
        settled.add(i)
    return sorted(settled)


def _with_agent(
    lines: list[Line], agent: StructureAgent, rules: int
) -> tuple[list[tuple[int, Part]], set[int]] | None:
    """The agent's starts and domains, checked: existing candidate lines, never a section;
    kept only when they give more subject-like parts than the rules."""
    pool = candidates(lines)
    answer = agent(pool)
    if answer is None:
        return None
    allowed = {c.id for c in pool if c.role != "rubrique"}
    domains = {i for i in answer[1] if i in allowed}
    starts = _settle({i for i in answer[0] if i in allowed} - domains, pool)
    domains -= set(starts)
    if not starts:
        return None
    for i in domains:
        head = lines[i].heading
        if head is None:
            levels = [x.heading.level for x in lines if x.heading]
            head = Heading(text=lines[i].line.text.strip()[:300], page=lines[i].line.page,
                           level=min(levels, default=2), role="domaine")  # fmt: skip
        lines[i].heading = head.model_copy(update={"role": "domaine"})
    _as_subject(lines, starts)
    found = _subjects(lines, starts, labelled=True)
    return (found, domains) if len(found) > rules else None


_NUMBERED = re.compile(r"^\s*(\d{1,2})[.)]\s+\S")


def _numbered_sheet(lines: list[Line]) -> int | None:
    """One subject written as one numbered sequence of rubrics ('1. Domaine du projet' …
    '7. Profil recherché'): at least 3 known rubrics, numbered 1..n without restarting
    (a catalogue repeats its sequence per subject). Returns the subject title's index: the
    largest title written before the first rubric."""
    numbered: list[tuple[int, int]] = []
    for i, item in enumerate(lines):
        found = _NUMBERED.match(item.line.text) if item.heading is not None else None
        if found:
            numbered.append((i, int(found.group(1))))
    numbers = [n for _, n in numbered]
    known = sum(_protected(lines[i].line.text) for i, _ in numbered)
    if known < 3 or numbers != sorted(set(numbers)) or numbers[0] != 1:
        return None
    before = [i for i in range(numbered[0][0]) if lines[i].heading is not None]
    if not before:
        return None
    return max(before, key=lambda i: (lines[i].line.font_size, lines[i].line.bold, -i))


def _sheet_summary(sheet: Sheet, body: list[LayoutLine]) -> str:
    """The first sentence-like paragraph of the sheet, copied (no rewording)."""
    title = norm(sheet.title)
    for line in body:
        text = line.text.strip()
        if len(text.split()) >= 8 and norm(text) not in title and "@" not in text:
            return _clip(text, SUMMARY_CHARACTERS)
    return ""


def _from_template(template: Template, max_characters: int) -> Reading:
    headings: list[Heading] = []
    subjects: list[Found] = []
    warnings = ["subjects_cut_by_template"]
    family: str | None = None
    for sheet in template.sheets[:MAX_SUBJECTS]:
        page = sheet.pages[0]
        if sheet.families and sheet.families[0] != family:
            family = sheet.families[0]
            note = _clip(sheet.family_note, EXCERPT_CHARACTERS)
            headings.append(
                Heading(text=family[:300], page=page, level=1, role="domaine", excerpt=note)
            )
        titled = {id(line) for line in sheet.title_lines}
        kept = [
            line.model_copy(update={"text": unspaced(line.text)})
            for line in sheet.lines
            if id(line) not in titled and not is_code(line_key(line.text))
        ]
        body = read(kept, heading=_protected).lines
        summary = _sheet_summary(sheet, body)
        headings.append(
            Heading(text=sheet.title[:300], page=page, level=2, role="sujet", excerpt=summary)
        )
        headings += [
            Heading(text=line.text.strip()[:300], page=line.page, level=3, role="rubrique")
            for line in sheet.rubrics
            if _protected(line.text)
        ]
        # The title first, as the reader found it: the extraction then names it correctly.
        text = "\n".join([sheet.title, *(line.text.strip() for line in body)])
        if len(text) > max_characters:
            text = text[:max_characters].rsplit("\n", 1)[0]
            warnings.append("subject_text_truncated")
        subjects.append(
            Found(
                title=sheet.title,
                page=page,
                last_page=sheet.pages[-1],
                text=text,
                section=" · ".join(sheet.families) or None,
                summary=summary,
            )
        )
    if len(template.sheets) > MAX_SUBJECTS:
        warnings.append("too_many_subjects")
    if len(headings) > MAX_OUTLINE:
        warnings.append("outline_truncated")
    kind: DocumentKind = "catalogue" if len(subjects) >= 2 else "sujet"
    return Reading(kind, headings[:MAX_OUTLINE], subjects, warnings, "template")


def read_subjects(
    layout: DocumentLayout,
    max_characters: int = 20_000,
    agent: StructureAgent | None = None,
) -> Reading:
    template = find_template(layout)
    if template is not None:  # one repeated sheet per subject (ADR-058): no guessing needed
        return _from_template(template, max_characters)
    lines = outline(layout)
    warnings: list[str] = []
    method: ReadingMethod = "none"
    found: list[tuple[int, Part]] = []
    labelled = _starts(lines, lambda item: bool(item.heading and item.heading.role == "sujet"))
    single = None if labelled else _numbered_sheet(lines)
    if single is not None:  # one subject written as numbered rubrics 1..n (ADR-058)
        found = [(single, Part(lines[single].heading, [item.line for item in lines[single:]]))]
        method = "whole_document"
    elif labelled:
        found = _subjects(lines, labelled, labelled=True)
        method = "labels"
    if not found:
        # Ties go to the first: a page per subject is the surest sign, a same-size sub-title
        # before a repeated section ('Environnement' above 'Compétences') can fool the template.
        ways: list[tuple[ReadingMethod, list[int], bool]] = [
            ("contents", _by_contents(lines), True),
            ("pages", _by_pages(lines), False),
            ("repeated_sections", _by_repeated_sections(lines), False),
        ]
        levels = sorted({i.heading.level for i in lines if i.heading and i.heading.role == "titre"})
        ways += [("title_size", _by_level(lines, level), False) for level in levels]
        for way, starts, loose in ways:
            same = way != "pages"
            parts = _subjects(lines, starts, labelled=loose, same_level=same) if starts else []
            if len(parts) >= 2 and len(parts) > len(found):
                found, method = parts, way
    if not found:
        whole = Part(None, [item.line for item in lines])
        if lines and _subject_like(whole, labelled=False):
            first = next(
                (i for i, x in enumerate(lines) if x.heading and x.heading.role != "rubrique"), 0
            )
            found, method = [(first, Part(lines[first].heading, whole.lines))], "whole_document"
    domains: set[int] = set()
    if agent is not None and method in ("title_size", "whole_document", "none"):
        rules = len(found)
        snapshot = [Line(x.line, x.heading) for x in lines]
        checked = _with_agent(snapshot, agent, rules)
        if checked is not None:
            lines, (found, domains), method = snapshot, checked, "local_model"
    if method in ("repeated_sections", "pages", "title_size", "local_model"):
        _as_subject(lines, [s for s, _ in found])
    found, mentions, repeated = _once(found, lines)
    warnings += repeated
    chosen = {start for start, _ in found}
    for i in range(len(lines)):  # a 'Sujet n' line that starts no kept subject: a title
        if i not in chosen:
            _demote(lines, i)
    for start, part in found:  # the same title written elsewhere (contents, overview page)
        cited = _cited(lines, part)
        if cited:
            mentions[start] = sorted(set(mentions.get(start, [])) | cited)
            warnings.append("subject_mentioned_more_than_once")
    domains |= _domains(lines, [s for s, _ in found])  # the agent's, checked, and the rules'
    for i in domains:
        head = lines[i].heading
        if head is not None and head.role != "domaine":
            lines[i].heading = head.model_copy(update={"role": "domaine"})
    under = _sections(lines, [s for s, _ in found], domains)
    if method == "whole_document":
        warnings.append("whole_document_is_one_subject")
    elif method not in ("labels", "none"):
        warnings.append(f"subjects_cut_by_{method}")
    if len(found) > MAX_SUBJECTS:
        found = found[:MAX_SUBJECTS]
        warnings.append("too_many_subjects")
    subjects: list[Found] = []
    for start, part in found:
        text = part.text
        if len(text) > max_characters:
            text = text[:max_characters].rsplit("\n", 1)[0]
            warnings.append("subject_text_truncated")
        subjects.append(
            Found(
                title=_title(part),
                page=part.lines[0].page,
                last_page=part.lines[-1].page,
                text=text,
                section=under.get(start),
                summary=_summary(part, lines),
                mentions=mentions.get(start, []),
            )
        )
    for i, item in enumerate(lines):  # subject titles placed: excerpts stop at them
        if item.heading is not None:
            _excerpt(lines, i)
    headings = [item.heading for item in lines if item.heading is not None]
    kind: DocumentKind = "catalogue" if len(subjects) >= 2 else "sujet" if subjects else "autre"
    if len(headings) > MAX_OUTLINE:
        warnings.append("outline_truncated")
    return Reading(kind, headings[:MAX_OUTLINE], subjects, list(dict.fromkeys(warnings)), method)
