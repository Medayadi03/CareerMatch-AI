"""Shared document reader in 4 steps (ADR-054), deterministic, no model call.

1. Page: each page on its own; running headers, footers and page numbers set aside (a line
   at the top or bottom of a page, repeated on several pages, digits aside).
2. Line: each line gets a role: title (bold or larger), label ('Durée : 6 mois'), bullet,
   or text.
3. Lines: a line that continues the previous one is joined to it ('Construire un chatbot
   RAG avec LangChain et une' + 'base vectorielle'): no final punctuation before it, and it
   opens in lower case or the previous line ends on a comma, a hyphen or a link word. With
   the PDF's geometry: same size, not bold, same column, small gap; without geometry
   (pasted text, screenshot), only a long line or a clear link word is continued.
4. Pages: the last line of a page and the first line of the next are joined by the same
   test, so a sentence or a list item cut by the page break is whole again. Sections
   continued on the next page then simply go on (the line stream has no page break left
   inside them); catalogues also regroup a subject's pages (app/subjects/reader.py).

Every joined line keeps the id of its first line; `joined` maps it to all the ids it holds,
so the evidence still points at the source lines. Used by every entry: offers (text, PDF,
screenshot), the offer search and the subjects of a PDF catalogue.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Literal

from app.documents.layout import LayoutLine
from app.extraction.grounding import norm

READER_VERSION = "document-reader-v1"
LineRole = Literal["title", "label", "bullet", "text"]

EDGE = 2  # lines at the top and at the bottom of a page
MIN_PAGES = 3  # a header repeats on 3 pages at least...
SHARE = 0.3  # ...and on 30 % of the pages with text
LARGER = 1.15  # a title is 15 % larger than the body text
SAME_SIZE = 0.6  # points
GAP = 0.9  # gap below a line, in line heights, still inside one paragraph
LONG_LINE = 6  # words: a line that long, cut without punctuation, was wrapped
_PAGE_NUMBER = re.compile(
    r"^(?:page|p\.)?\s*[-–—]?\s*\d{1,3}\s*[-–—]?\s*(?:(?:/|sur|of)\s*\d{1,3})?$", re.IGNORECASE
)
_BULLET = re.compile(r"^\s*(?:[•·▪●◦*>✓✔➢➤→–-]|\d{1,2}[.)])\s+")
_LABEL = re.compile(r"^[^:]{1,40}\s?:\s*\S")
_ENDS_SENTENCE = re.compile(r"[.!?;:…]\s*$")
_LINKS = {
    "de", "du", "des", "d'", "la", "le", "les", "l'", "un", "une", "et", "ou", "avec", "pour",
    "en", "à", "a", "au", "aux", "sur", "par", "dans", "sans", "vers", "chez", "entre", "que",
    "qui", "afin", "of", "and", "or", "with", "for", "the", "to", "in", "on", "by", "from",
}  # fmt: skip


@dataclass
class DocumentReading:
    lines: list[LayoutLine]
    roles: dict[str, LineRole] = field(default_factory=dict)  # line id -> role
    removed: list[LayoutLine] = field(default_factory=list)  # page furniture
    joined: dict[str, list[str]] = field(default_factory=dict)  # kept id -> ids it holds


# ---------------------------------------------------------------- 1. page by page


def _key(text: str) -> str:
    return re.sub(r"\d+", "#", norm(text)).strip()


def _edges(lines: list[LayoutLine]) -> list[LayoutLine]:
    if len(lines) <= 2 * EDGE:
        return lines
    return lines[:EDGE] + lines[-EDGE:]


def _pages(lines: Sequence[LayoutLine]) -> list[list[LayoutLine]]:
    pages: dict[int, list[LayoutLine]] = {}
    for line in lines:
        if line.text.strip():
            pages.setdefault(line.page, []).append(line)
    return [pages[number] for number in sorted(pages)]


def furniture(
    lines: Sequence[LayoutLine], keep: Callable[[LayoutLine], bool] | None = None
) -> set[int]:
    """id() of the lines that are page furniture; `keep`: lines never removed (subject
    labels, section headings, even when every page starts with 'Contexte')."""
    pages = _pages(lines)
    if len(pages) < 2:
        return set()
    protected = keep or (lambda _: False)
    seen: dict[str, set[int]] = {}
    found: set[int] = set()
    for number, page in enumerate(pages):
        for line in _edges(page):
            if protected(line):
                continue
            if _PAGE_NUMBER.match(line.text.strip()):
                found.add(id(line))
                continue
            key = _key(line.text)
            if len(key) >= 2:
                seen.setdefault(key, set()).add(number)
    threshold = max(MIN_PAGES, math.ceil(SHARE * len(pages)))
    repeated = {key for key, numbers in seen.items() if len(numbers) >= threshold}
    # Two pages: a line on both, written smaller than the body text, is a running header
    # or footer too (a 2-page offer, measured on offer-pdf-eval-v1).
    body = _body_size([line for page in pages for line in page])
    small = {
        _key(line.text)
        for page in pages
        for line in _edges(page)
        if body and line.font_size and line.font_size < body - SAME_SIZE
    }
    pair = {key for key, numbers in seen.items() if len(numbers) == 2 == len(pages)} & small
    for page in pages:
        for line in _edges(page):
            if not protected(line) and _key(line.text) in repeated | pair:
                found.add(id(line))
    return found


# ---------------------------------------------------------------- 2. line by line


def _geometry(line: LayoutLine) -> bool:
    return line.exact_geometry and line.bbox[3] > line.bbox[1]


def _body_size(lines: Sequence[LayoutLine]) -> float:
    sizes = sorted(round(line.font_size, 1) for line in lines if line.font_size)
    return sizes[len(sizes) // 2] if sizes else 0.0


def role_of(line: LayoutLine, body: float, heading: Callable[[str], bool]) -> LineRole:
    text = line.text.strip()
    if heading(text) or line.bold or (body and line.font_size >= body * LARGER):
        return "title"
    if _BULLET.match(text):
        return "bullet"
    if _LABEL.match(text):
        return "label"
    return "text"


# ---------------------------------------------------------------- 3 and 4. relations


def _last_word(text: str) -> str:
    words = norm(text).split()
    return words[-1] if words else ""


def _text_continues(
    previous: str, current: str, geometry: bool, item: Callable[[str], bool] | None = None
) -> bool:
    """The words alone: `current` goes on with the sentence `previous` left open."""
    previous, current = previous.rstrip(), current.strip()
    if not previous or not current or _ENDS_SENTENCE.search(previous):
        return False
    linked = previous.endswith((",", "-", "(", "/")) or _last_word(previous) in _LINKS
    lower = current[0].islower()
    if geometry:
        return lower or linked
    # No geometry: a short line followed by a lower-case one may be a list without bullets.
    # `item`: the line opens a new item of a list ('participer aux revues', an infinitive).
    long_line = len(previous.split()) >= LONG_LINE
    return linked or (lower and long_line and not (item is not None and item(current)))


def _same_paragraph(previous: LayoutLine, current: LayoutLine) -> bool:
    """The PDF's geometry: same size, same column, a small gap, the next line not to the
    left of the paragraph (a bullet's text goes on under its first word)."""
    if abs(previous.font_size - current.font_size) > SAME_SIZE or current.bold:
        return False
    if previous.column != current.column and -1 not in (previous.column, current.column):
        return False  # -1: a line wider than a column (left edge and gap still checked)
    height = max(previous.bbox[3] - previous.bbox[1], current.bbox[3] - current.bbox[1], 1.0)
    gap = current.bbox[1] - previous.bbox[3]
    return -height / 2 <= gap <= GAP * height and current.bbox[0] >= previous.bbox[0] - 2


def _joinable(
    previous: LayoutLine,
    current: LayoutLine,
    roles: dict[str, LineRole],
    across_pages: bool,
    item: Callable[[str], bool] | None = None,
) -> bool:
    if roles.get(previous.id) == "title" or roles.get(current.id) != "text":
        return False  # a title, a bullet or a label never continues a line
    geometry = _geometry(previous) and _geometry(current)
    if geometry and not across_pages and not _same_paragraph(previous, current):
        return False
    if (
        geometry
        and across_pages
        and (abs(previous.font_size - current.font_size) > SAME_SIZE or current.bold)
    ):
        return False
    return _text_continues(previous.text, current.text, geometry, item)


def _join(first: LayoutLine, second: LayoutLine) -> LayoutLine:
    left, right = first.text.rstrip(), second.text.strip()
    text = f"{left}{right}" if left.endswith("-") and right[:1].islower() else f"{left} {right}"
    update: dict[str, object] = {"text": text, "end": max(first.end, second.end)}
    if first.page == second.page and _geometry(first) and _geometry(second):
        update["bbox"] = (
            min(first.bbox[0], second.bbox[0]),
            min(first.bbox[1], second.bbox[1]),
            max(first.bbox[2], second.bbox[2]),
            max(first.bbox[3], second.bbox[3]),
        )
    return first.model_copy(update=update)


def read(
    lines: Sequence[LayoutLine],
    heading: Callable[[str], bool] | None = None,
    keep: Callable[[LayoutLine], bool] | None = None,
    item: Callable[[str], bool] | None = None,
) -> DocumentReading:
    """The 4 steps on lines in reading order (any number of pages). `heading`: text known
    to be a heading (never joined, never furniture); `keep`: lines never removed; `item`:
    a line that opens a list item (used without geometry, where bullets may be missing)."""
    is_heading = heading or (lambda _: False)

    def protected(line: LayoutLine) -> bool:
        return is_heading(line.text.strip()) or (keep is not None and keep(line))

    removed_ids = furniture(lines, protected)
    content = [line for line in lines if line.text.strip() and id(line) not in removed_ids]
    removed = [line for line in lines if id(line) in removed_ids]
    body = _body_size(content)
    roles = {line.id: role_of(line, body, is_heading) for line in content}
    result: list[LayoutLine] = []
    joined: dict[str, list[str]] = {}
    for line in content:
        across = line.page != result[-1].page if result else False
        if result and line.id and _joinable(result[-1], line, roles, across, item):
            first = result[-1]
            joined.setdefault(first.id, [first.id]).append(line.id)
            result[-1] = _join(first, line)
            continue
        result.append(line)
    return DocumentReading(result, roles, removed, joined)
