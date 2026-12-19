"""Catalogues built from one repeated sheet template (ADR-058), read without any model.

Real company catalogues (measured on 4 real PDFs, 2026-12-18) print every subject on the
same sheet: the same rubric lines on every subject page ('DESCRIPTION', 'Stack &
mots-clés', 'Profil du candidat', 'Postule avec la référence 1.1'), a reference code, a
family ('IA & DATA') and the subject's title, often all in the same font size. Size-based
reading then sees no title, and rubric lines repeated on every page were taken for subjects.

Here, page by page:
1. key of a line: its text, accents and case aside, digits masked ('Sujet 1.1' = 'Sujet 2.3')
2. template: keys present on many pages together; a page that carries most of them is a
   subject sheet; keys on (nearly) every page are page furniture, not the template
3. on a sheet: template lines are rubrics, codes and numbers are references, a short line
   shared by a few sheets is the family; the title is the most prominent run of lines of
   the same style (largest font, bold first), joined across its line breaks
4. a sheet whose closing line (the template's usual last line) is missing continues on the
   next page when that page carries it
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field

from app.documents.layout import DocumentLayout, LayoutLine
from app.extraction.grounding import norm

MIN_SHEETS = 3  # fewer sheets: no template can be told apart from chance
MIN_KEYS = 3
TEMPLATE_SHARE = 0.5  # a template key is on at least half of the sheets
FURNITURE_SHARE = 0.8  # on (nearly) every page of the document: header or footer
MAX_KEY = 90
DIVIDER_LINES = 6
MIN_COLUMN_LINES = 3
_CODE = re.compile(r"^[\W_]*(?:[a-z]{1,6}[\W_]*)?#(?:[\W_]*#)*[\W_]*$")
_CONTACT = re.compile(r"@|https?://|www\.", re.IGNORECASE)
_SPACED = re.compile(r"^(?:\S ){3,}\S")
_BULLET = re.compile(r"^\s*[-•*▪–]\s")


def _words(text: str) -> int:
    return sum(any(c.isalpha() for c in word) for word in text.split())


def line_key(text: str) -> str:
    key = re.sub(r"\d+", "#", norm(unspaced(text)))
    return re.sub(r"\s+", " ", key).strip(" :→-–·|•")


def is_code(key: str) -> bool:
    """'01', '1.1', 'PFE-2027-01', 'Réf. 3': a reference, never a title."""
    return bool(_CODE.match(key)) or not re.search(r"[a-z]{2}", key)


def unspaced(text: str) -> str:
    """'P R O J E T  1  ·  S A N T É' -> 'PROJET 1 · SANTÉ' (letter-spaced display text)."""
    if not _SPACED.match(text.strip()):
        return text.strip()
    words = re.split(r"\s{2,}", text.strip())
    return " ".join(w.replace(" ", "") for w in words)


@dataclass
class Sheet:
    pages: list[int]
    title: str
    title_lines: list[LayoutLine]
    families: list[str]
    lines: list[LayoutLine]  # reading order, page furniture left out
    rubrics: list[LayoutLine] = field(default_factory=list)
    family_note: str = ""  # the words under a divider page's title, copied


@dataclass
class Template:
    keys: set[str]
    furniture: set[str]
    sheets: list[Sheet]


def _pages(layout: DocumentLayout) -> dict[int, list[LayoutLine]]:
    return {p.page: [ln for ln in p.lines if ln.text.strip()] for p in layout.pages}


def _template_keys(pages: dict[int, list[LayoutLine]]) -> tuple[set[str], set[str], list[int]]:
    seen: dict[str, set[int]] = defaultdict(set)
    for number, lines in pages.items():
        for line in lines:
            key = line_key(line.text)
            if key and len(key) <= MAX_KEY and not is_code(key):
                seen[key].add(number)
    recurring = {k for k, where in seen.items() if len(where) >= MIN_SHEETS}
    furniture = {k for k in recurring if len(seen[k]) >= FURNITURE_SHARE * len(pages)}
    usable = recurring - furniture
    on_page = {n: {line_key(ln.text) for ln in lines} & usable for n, lines in pages.items()}
    candidates = [n for n, keys in on_page.items() if len(keys) >= MIN_KEYS]
    if len(candidates) < MIN_SHEETS:
        return set(), furniture, []
    keys = {
        k
        for k in usable
        if sum(k in on_page[n] for n in candidates) >= TEMPLATE_SHARE * len(candidates)
    }
    need = max(MIN_KEYS, round(TEMPLATE_SHARE * len(keys)))
    sheets = sorted(n for n in pages if len(on_page[n] & keys) >= need)
    return keys, furniture, sheets


def _closing_keys(
    keys: set[str], pages: dict[int, list[LayoutLine]], sheets: list[int]
) -> set[str]:
    """The template line a sheet usually ends with ('Postule avec la référence 1.1')."""
    last: dict[str, int] = defaultdict(int)
    for n in sheets:
        ending = [line_key(ln.text) for ln in pages[n] if line_key(ln.text) in keys]
        if ending:
            last[ending[-1]] += 1
    return {k for k, count in last.items() if count >= TEMPLATE_SHARE * len(sheets)}


def _title(
    lines: list[LayoutLine],
    breaks: set[int],
    skipped: set[int],
    repeated: set[str],
    keyed: set[int],
) -> list[LayoutLine]:
    """The most prominent run of consecutive lines of the same style. A rubric line ends a
    run; a code between two title lines ('Supervision … avec' / '04' / 'Zabbix') does not."""
    runs: list[list[LayoutLine]] = []
    open_run = False
    for i, line in enumerate(lines):
        if i in skipped:
            continue
        style = (round(line.font_size), line.bold)
        same = open_run and runs and (round(runs[-1][-1].font_size), runs[-1][-1].bold) == style
        if i in breaks and not (same and i in keyed):
            # A template line ends the title, unless it is written in the title's own style
            # right after it (a title word that is also a chip on other sheets: 'frontend').
            open_run = False
            continue
        if same:
            runs[-1].append(line)
        else:
            runs.append([line])
        open_run = True
    runs = [
        r
        for r in runs
        if sum(len(ln.text.split()) for ln in r) >= 2
        and not (len(r) == 1 and line_key(r[0].text) in repeated)  # a family, not a title
    ]
    if not runs:
        return []

    def weight(run: list[LayoutLine]) -> tuple[int, bool, int]:
        return round(run[0].font_size), run[0].bold, sum(len(ln.text) for ln in run)

    return max(runs, key=weight)[:4]  # a title runs over a few lines, never a paragraph


def _joined(parts: Iterable[str]) -> str:
    """Title lines joined; a word cut by a hyphen at a line end is glued back ('multi-
    rôle' -> 'multi-rôle')."""
    title = ""
    for part in (p.strip() for p in parts):
        title += part if title.endswith("-") or not title else " " + part
    return title


def _upper(text: str) -> bool:
    letters = [c for c in text if c.isalpha()]
    return len(letters) >= 2 and sum(c.isupper() for c in letters) >= 0.8 * len(letters)


def _columns(lines: list[LayoutLine], below: float) -> list[LayoutLine]:
    """A two-column sheet read as written: the header (down to the title), then the left
    column top to bottom, then the right one. The layout's column numbers are not reliable
    on designed sheets (many lines spanning or unassigned), so the x position decides."""
    if not lines:
        return lines
    middle = (min(ln.bbox[0] for ln in lines) + max(ln.bbox[2] for ln in lines)) / 2
    head = [ln for ln in lines if ln.bbox[1] <= below]
    rest = [ln for ln in lines if ln.bbox[1] > below]
    right = [ln for ln in rest if ln.bbox[0] >= middle]
    left = [ln for ln in rest if ln.bbox[0] < middle]
    if len(right) < MIN_COLUMN_LINES or len(left) < MIN_COLUMN_LINES:
        return lines

    def order(group: list[LayoutLine]) -> list[LayoutLine]:
        return sorted(group, key=lambda ln: (round(ln.bbox[1]), ln.bbox[0]))

    return head + order(left) + order(right)


def find_template(layout: DocumentLayout) -> Template | None:
    pages = _pages(layout)
    if len(pages) < MIN_SHEETS:
        return None
    keys, furniture, numbers = _template_keys(pages)
    if len(numbers) < MIN_SHEETS:
        return None
    closing = _closing_keys(keys, pages, numbers)
    # Shared lines: written on a few sheets, not part of the template (a family, a chip).
    shared: dict[str, set[int]] = defaultdict(set)
    for n in numbers:
        for line in pages[n]:
            key = line_key(line.text)
            if key and key not in keys and key not in furniture and not is_code(key):
                shared[key].add(n)

    # A divider page between sheets ('Intelligence artificielle' alone on its page) names
    # the domain of the sheets that follow it, when they carry none of their own.
    dividers: dict[int, tuple[str, str]] = {}
    current: tuple[str, str] | None = None
    for n in sorted(pages):
        content = [ln for ln in pages[n] if line_key(ln.text) not in furniture]
        if n in numbers:
            if current:
                dividers[n] = current
        elif 0 < len(content) <= DIVIDER_LINES:
            top = max(content, key=lambda ln: (ln.font_size, ln.bold))
            note = " ".join(ln.text.strip() for ln in content if ln is not top)
            current = (unspaced(top.text), note)

    sheets: list[Sheet] = []
    for position, n in enumerate(numbers):
        own = [n]
        page_keys = {line_key(ln.text) for ln in pages[n]}
        following = numbers[position + 1] if position + 1 < len(numbers) else max(pages) + 1
        if closing and not page_keys & closing:
            for extra in range(n + 1, min(following, n + 3)):
                own.append(extra)
                if {line_key(ln.text) for ln in pages.get(extra, [])} & closing:
                    break
            else:
                own = [n]  # no closing line found: the sheet stands alone
        rubrics = [ln for p in own for ln in pages.get(p, []) if line_key(ln.text) in keys]
        page = pages[n]
        page_keys_in_order = [line_key(ln.text) for ln in page]
        breaks = {
            i
            for i, key in enumerate(page_keys_in_order)
            if not key or key in keys or key in furniture or _CONTACT.search(page[i].text)
        }
        skipped = {i for i, key in enumerate(page_keys_in_order) if key and is_code(key)} - breaks
        repeated = {k for k, where in shared.items() if len(where) >= 2}
        keyed = {i for i, key in enumerate(page_keys_in_order) if key in keys}
        title_lines = _title(page, breaks, skipped, repeated, keyed)
        first = min((page.index(ln) for ln in title_lines), default=len(page))
        last = max((page.index(ln) for ln in title_lines), default=len(page))
        header_end = min((i for i in keyed if i > last), default=len(page))
        chosen = {id(ln) for ln in title_lines}
        names = [
            unspaced(ln.text)
            for i, ln in enumerate(page)
            if id(ln) not in chosen
            and i not in breaks
            and i not in skipped
            and _words(unspaced(ln.text)) <= 8
            and not _BULLET.match(ln.text)
            and (
                i < first or (i < header_end and _upper(ln.text) and _words(unspaced(ln.text)) >= 2)
            )
        ]
        below = max((ln.bbox[3] for ln in title_lines), default=0.0)
        lines = [
            ln
            for p in own
            for ln in _columns(pages.get(p, []), below if p == n else 0.0)
            if line_key(ln.text) not in furniture
        ]
        sheets.append(
            Sheet(
                pages=own,
                title=_joined(ln.text for ln in title_lines),
                title_lines=title_lines,
                families=list(dict.fromkeys(names))[:2]
                or ([dividers[n][0]] if n in dividers else []),
                family_note=dividers[n][1] if n in dividers and not names else "",
                lines=lines,
                rubrics=rubrics,
            )
        )
    sheets = [s for s in sheets if s.title]
    if len(sheets) < MIN_SHEETS:
        return None
    return Template(keys=keys, furniture=furniture, sheets=sheets)
