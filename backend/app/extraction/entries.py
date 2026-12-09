"""Turn per-line LLM labels into verified entries.

Division of labour (each part chosen from observed failures of a 4B local model):
- model: which lines start an item, title/organization/location, technologies in prose;
- code: line positions (model line numbers are unreliable), item spans, highlights,
  exact date spans (model truncated 'Juillet 2023' to 'Juillet 2'), lexicon technologies
  on lines the model skipped, and rejection of anything absent from the source.
"""

import re
from typing import Literal

from app.documents.layout import LayoutLine
from app.documents.structured import CANONICAL, TECH_PATTERN
from app.extraction.grounding import find_lines, is_common_word_use, join_lines, norm, parse_dates
from app.extraction.models import EntriesDraft, Entry, FieldOrigin, LineLabel, Rejection
from app.extraction.prompts import render_line

_MONTH = (
    r"janv(?:ier)?|f[ée]vr?(?:ier)?|mars|avr(?:il)?|mai|juin|juil(?:let)?|ao[uû]t|"
    r"sept?(?:embre)?|oct(?:obre)?|nov(?:embre)?|d[ée]c(?:embre)?|"
    r"jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|"
    r"sep(?:tember)?|october|november|december"
)
_POINT = (
    rf"(?:(?:{_MONTH})\.?\s+(?:19|20)\d{{2}}|\d{{1,2}}/(?:19|20)\d{{2}}|(?:19|20)\d{{2}}|"
    r"pr[ée]sent|aujourd['’]hui|actuellement|en cours|current|now|ongoing)"
)
DATE_SPAN = re.compile(
    rf"(?<![\w/]){_POINT}(?:\s*(?:[-–—·]|à|au|to|until)\s*{_POINT})?(?![\w/])", re.IGNORECASE
)
_SEPARATOR = re.compile(r"\s+[|·—–-]\s+|\s{3,}|\s*,\s+")


def _date_on_line(line: LayoutLine, hint: str | None) -> str | None:
    """The full date expression on the title line, preferring the one the model pointed at."""
    matches = [m.group() for m in DATE_SPAN.finditer(line.text)]
    if not matches:
        return None
    if hint and norm(hint):
        for match in matches:
            if norm(hint) in norm(match) or norm(match) in norm(hint):
                return match
    return max(matches, key=len)


BULLET_START = re.compile(r"^\s*[•·▪●◦*>–-]\s+")
TECH_LABEL = re.compile(
    r"^\s*(?:[•·▪●◦*>–-]\s*)?(?:technologies|technos?|tech stack|stack(?: technique)?|"
    r"outils|tools|environnement(?: technique)?)\s*:\s*(?P<items>.+)$",
    re.IGNORECASE,
)


def is_date_only(line: LayoutLine) -> bool:
    return bool(DATE_SPAN.search(line.text)) and not re.sub(
        r"[\s|·—–,()-]", "", DATE_SPAN.sub("", line.text)
    )


def group_details(span: list[LayoutLine], skip: set[int]) -> tuple[list[str], list[str]]:
    """Physical lines -> logical details (deterministic, no model call).

    - a bullet line starts a detail; following non-bullet lines continue it (wrapped
      text: 'sur plusieurs' + 'appareils.' is ONE bullet);
    - 'Technologies : a, b' feeds the technology list, not the description.
    Returns (highlights, labelled technologies).
    """
    highlights: list[list[str]] = []
    technologies: list[str] = []
    bulleted = False
    for index, line in enumerate(span):
        if index in skip:
            continue
        text = line.text.strip()
        labelled = TECH_LABEL.match(text)
        if labelled:
            items = re.split(r"[,;/]", labelled.group("items"))
            technologies += [i.strip().rstrip(".").strip() for i in items if i.strip(" .")]
            bulleted = False
            continue
        if BULLET_START.match(text):
            highlights.append([BULLET_START.sub("", text)])
            bulleted = True
        elif bulleted and highlights and not line.bold:
            highlights[-1].append(text)
        else:
            highlights.append([render_line(line).removeprefix("- ").strip()])
            bulleted = False
    return [join_lines(parts) for parts in highlights], technologies


# Common nouns a model appends to a tool name ('Helm charts', 'Prometheus monitoring').
_GENERIC_TAIL = {
    "charts", "chart", "monitoring", "cluster", "clusters", "pipelines", "pipeline",
    "dashboards", "dashboard", "functions", "scripts", "models", "model", "api", "apis",
}  # fmt: skip
_QUANTITY = re.compile(r"^\d[\d.,]*\s*[kKmM]?\b")


def clean_technology(value: str) -> str | None:
    """Strip generic tails from a model technology; drop quantities ('40k articles')."""
    value = value.strip().rstrip(".")
    if not value or _QUANTITY.match(value):
        return None
    words = value.split()
    while len(words) > 1 and words[-1].casefold() in _GENERIC_TAIL:
        words.pop()
    return " ".join(words)


def _complete(value: str | None, segments: list[str]) -> str | None:
    """A value cut short by the model ('Université de Carth') -> its whole heading segment."""
    if not value:
        return value
    for segment in segments:
        if norm(segment) != norm(value) and norm(segment).startswith(norm(value)):
            return segment
    return value


def _is_header_line(line: LayoutLine) -> bool:
    """Short, non-bullet, non-sentence line: an organization, a place, a date."""
    text = line.text.strip()
    return bool(
        text
        and not BULLET_START.match(text)
        and not TECH_LABEL.match(text)
        and len(text.split()) <= 14
        and not text.endswith((".", ";", ":"))
    )


def _header_lines(
    lines: list[LayoutLine], anchor: int, end: int, skip: set[int], start: int
) -> list[int]:
    """Up to 3 header lines right after the title, before the first detail."""
    header: list[int] = []
    index = anchor + 1
    while index < end and len(header) < 3:
        if index - start not in skip:
            if not _is_header_line(lines[index]):
                break
            header.append(index)
        index += 1
    return header


_INSTITUTION = re.compile(
    r"\b(?:[ée]cole|universit[ée]|university|facult[ée]|faculty|institut[e]?|lyc[ée]e|"
    r"college|coll[èe]ge|academy|acad[ée]mie|school|iset|ensi|enit|fst|fss|isg|esprit|insat)\b",
    re.IGNORECASE,
)


def _names_organization(line: LayoutLine, kind: str) -> bool:
    """Whether a header line names the organization (no model value was given)."""
    text = DATE_SPAN.sub(" ", line.text).strip()
    if not text or text[0].islower():
        return False
    if kind == "education":
        return True  # under a degree, the next short line is the school
    if kind == "projects":
        return False  # under a project title, the next line is its pitch
    # Elsewhere a short capitalised line may be a sentence ('Refonte du site web'):
    # require an institution word or an 'Organization | City' shape.
    return bool(_INSTITUTION.search(text)) or len(heading_segments(line)) > 1


def heading_segments(line: LayoutLine) -> list[str]:
    """'Role — Org, City    Jun 2024 – Aug 2024' -> ['Role', 'Org', 'City'] (dates removed)."""
    text = DATE_SPAN.sub(" | ", line.text)
    return [part.strip(" |·—–-") for part in _SEPARATOR.split(text) if part.strip(" |·—–-")]


def _head(value: str | None) -> str | None:
    return _SEPARATOR.split(value, maxsplit=1)[0].strip() if value else None


def _find_from(value: str | None, lines: list[LayoutLine], start: int) -> int | None:
    if not value or not norm(value):
        return None
    found = find_lines(value, lines[start:])
    return start + found[0] if found else None


def _subheading_index(label: LineLabel, lines: list[LayoutLine], cursor: int) -> int | None:
    """A model 'subheading' is kept only if it is a whole, short, date-free source line."""
    index = _find_from(label.title, lines, cursor)
    if index is None or label.title is None:
        return None
    line = lines[index].text
    if DATE_SPAN.search(line) or len(line.split()) > 6 or norm(label.title) != norm(line):
        return None
    return index


_ROLE_SEPARATOR = re.compile(r"\s+:\s+")


def _add_parallel_items(
    items: list[tuple[int, LineLabel, list[str]]],
    lines: list[LayoutLine],
    subheadings: dict[int, Literal["layout", "llm"]],
) -> list[tuple[int, LineLabel, list[str]]]:
    """Item heads the model folded into the previous item (deterministic).

    A line styled like an item title (bold, same size) that carries its own date, on the
    line or right below, is a new item: 'Treasurer : IEEE Branch  Jan 2026' then
    'Treasurer : CS Meeting  Nov 2026' are two roles, not one role and its description
    (observed on a one-line-per-role activities section)."""
    anchors = {anchor for anchor, _, _ in items}
    added: list[tuple[int, LineLabel, list[str]]] = []
    for anchor, _, _ in items:
        title = lines[anchor]
        stop = min([i for i in (anchors | set(subheadings)) if i > anchor] + [len(lines)])
        title_dated = bool(DATE_SPAN.search(title.text)) or (
            anchor + 1 < stop and is_date_only(lines[anchor + 1])
        )
        # Only a dated bold title sets the pattern: a bold organization line under an
        # undated degree title is a header, not a new item.
        if not title.bold or not title_dated:
            continue
        for index in range(anchor + 1, stop):
            line = lines[index]
            text = line.text.strip()
            dated = bool(DATE_SPAN.search(text)) or (
                index + 1 < stop and is_date_only(lines[index + 1])
            )
            if (
                not line.bold
                or abs(line.font_size - title.font_size) > 0.5
                or is_date_only(line)
                or BULLET_START.match(text)
                or TECH_LABEL.match(text)
                or not dated
            ):
                continue
            head = DATE_SPAN.sub(" ", text).strip()
            parts = _ROLE_SEPARATOR.split(head, maxsplit=1)
            if len(parts) < 2:
                parts = heading_segments(line)[:2] or [head]
            label = LineLabel(
                line=index + 1,
                type="new_item",
                title=parts[0],
                organization=parts[1] if len(parts) > 1 else None,
                location=None,
                dates=None,
                technologies=[],
            )
            added.append((index, label, []))
    return sorted(items + added, key=lambda item: item[0])


def verify_entries(
    draft: EntriesDraft,
    lines: list[LayoutLine],
    kind: str,
    rejections: list[Rejection],
    layout_subheadings: set[int] | None = None,
) -> tuple[list[Entry], dict[int, Literal["layout", "llm"]]]:
    """Return verified entries and the sub-heading line indices (with their origin)."""
    subheadings: dict[int, Literal["layout", "llm"]] = dict.fromkeys(
        layout_subheadings or set(), "layout"
    )
    items: list[tuple[int, LineLabel, list[str]]] = []  # anchor, title label, model techs
    loose_techs: list[str] = []
    cursor = 0
    labels = list(draft.lines)
    for position, label in enumerate(labels):
        following = labels[position + 1] if position + 1 < len(labels) else None
        # A sub-heading groups items: when followed by details it is an item title
        # (observed: the first project title labelled 'subheading').
        if label.type == "subheading" and (following is None or following.type != "new_item"):
            labels[position] = label.model_copy(update={"type": "new_item"})
    for label in labels:
        if label.type == "subheading":
            index = _subheading_index(label, lines, cursor)
            if index is None:
                rejections.append(Rejection(field="subheading", reason="not_in_source"))
            else:
                subheadings.setdefault(index, "llm")
                cursor = index
            continue
        if label.type == "new_item":
            anchor = next(
                (
                    index
                    # The head of the title survives when the model loops inside the value.
                    for value in (label.title, _head(label.title), label.organization, label.dates)
                    if (index := _find_from(value, lines, cursor)) is not None
                ),
                None,
            )
            if anchor is None and not (label.title or label.organization or label.dates):
                # No value copied: fall back to the model's line number, bounded by order.
                index = label.line - 1
                if cursor <= index < len(lines) and index not in subheadings:
                    anchor = index
                    label = label.model_copy(update={"title": lines[index].text.strip()})
            if anchor is None:
                rejections.append(Rejection(field="item", reason="not_in_source"))
                continue
            if anchor in subheadings:
                continue  # layout already proved this line is a group title, not an item
            if items and items[-1][0] == anchor:
                # Same title line reported twice: one item split by the model; merge fields.
                prev = items[-1][1]
                for field in ("title", "organization", "location", "dates"):
                    if not getattr(prev, field) and getattr(label, field):
                        setattr(prev, field, getattr(label, field))
                items[-1][2].extend(label.technologies)
                continue
            cursor = anchor
            items.append((anchor, label.model_copy(), list(label.technologies)))
        elif items:
            items[-1][2].extend(label.technologies)
        else:
            loose_techs.extend(label.technologies)
    if not items:
        return [], subheadings
    if loose_techs:
        items[0][2].extend(loose_techs)
    items = _add_parallel_items(items, lines, subheadings)
    # Item spans stop at the next item OR the next sub-heading.
    boundaries = sorted({anchor for anchor, _, _ in items} | set(subheadings) | {len(lines)})

    result: list[Entry] = []
    for position, (anchor, label, model_techs) in enumerate(items):
        before = [i for i in subheadings if i < anchor]
        # Leading orphan lines join the first item, unless a sub-heading precedes it.
        start = 0 if position == 0 and not before else anchor
        end = next(b for b in boundaries if b > anchor)
        span = lines[start:end]
        subsection = render_line(lines[max(before)]).strip() if before else None
        title_line = lines[anchor]

        origins: dict[str, FieldOrigin] = {}
        segments = heading_segments(title_line)
        dates = _date_on_line(title_line, label.dates)
        skip = {anchor - start}
        # Dates written on the line below the title ('juin 2026 - sept. 2026').
        if not dates and anchor + 1 < end and is_date_only(lines[anchor + 1]):
            dates = _date_on_line(lines[anchor + 1], label.dates)
            skip.add(anchor + 1 - start)
        # Header lines: what sits between the title and the first detail ('ENET'Com',
        # 'Datalab | Sfax'). They hold organization/location, not description.
        header = _header_lines(lines, anchor, end, skip, start)
        if not dates:
            for index in header:
                if found_dates := _date_on_line(lines[index], label.dates):
                    dates = found_dates
                    break
        sources = [title_line, *(lines[i] for i in header)]

        def own(value: str | None, field: str, sources: list[LayoutLine] = sources) -> str | None:
            if not value or not norm(value):
                return None
            if find_lines(value, sources):
                return value.strip()
            rejections.append(Rejection(field=field, reason="not_in_source"))
            return None

        if dates:
            origins["dates"] = "rule"
        all_segments = segments + [s for i in header for s in heading_segments(lines[i])]
        organization = _complete(own(label.organization, "organization"), all_segments)
        location = _complete(own(label.location, "location"), all_segments)
        title = own(label.title, "title") or own(_head(label.title), "title")
        if title and not find_lines(title, [title_line]):
            title = None  # the title belongs to the title line, not to a header line
        if organization and title and norm(organization) == norm(title):
            organization = None  # observed: project title repeated as organization
        if location and (
            norm(location) == norm(title or "")
            or (organization and f" {norm(location)} " in f" {norm(organization)} ")
        ):
            location = None  # observed: organization (or a word of it) repeated as location
        if title:
            origins["title"] = "llm"
            # Whole title line copied: cut in front of another field it contains. A comma
            # inside a real title ('Stagiaire IA, projet Orion') is kept.
            for other in (organization, dates):
                position = title.casefold().find(other.casefold()) if other else -1
                if position > 0:
                    title, origins["title"] = title[:position].rstrip(" |·ꞏ—–-,"), "rule"
            if organization is None and len(segments) > 1 and norm(segments[1]) in norm(title):
                title, origins["title"] = segments[0], "rule"
        if organization:
            origins["organization"] = "llm"
        elif (
            kind != "projects" and len(segments) > 1 and title and norm(title) == norm(segments[0])
        ):
            # 'Role — Organization' convention; not applied to project titles ('Name — pitch').
            organization, origins["organization"] = segments[1], "rule"
        elif header and _names_organization(lines[header[0]], kind):
            # 'Cycle ingénieur…' then 'École nationale… (ENET'Com)' on the next line.
            first = heading_segments(lines[header[0]])
            organization, origins["organization"] = first[0], "rule"
            if location is None and len(first) > 1:
                location, origins["location"] = first[1], "rule"
        if location and "location" not in origins:
            origins["location"] = "llm"
        if location is None and organization:
            # A lone short line under the organization ('Sfax') is the place.
            for index in header:
                text = DATE_SPAN.sub(" ", lines[index].text).strip(" |·—–-,")
                if 0 < len(text.split()) <= 3 and norm(text) not in norm(organization):
                    location, origins["location"] = text, "rule"
                    break
        known = norm(" ".join(v for v in (organization, location, dates) if v))
        for index in header:
            rest = norm(DATE_SPAN.sub(" ", lines[index].text)).split()
            if rest and all(word in known.split() for word in rest):
                skip.add(index - start)  # fully used as a field: not a description line

        technologies: dict[str, str] = {}
        for raw in model_techs:
            value = clean_technology(raw) or ""
            key = norm(value)
            if not key or key in technologies:
                continue
            found = find_lines(value, span, whole_word=True)
            written = [line.text for line in span if find_lines(value, [line], whole_word=True)]
            if found and written and all(is_common_word_use(value, text) for text in written):
                # 'Création d'un tableau de bord' names a dashboard, not the BI tool Tableau.
                rejections.append(Rejection(field="technologies", reason="common_word"))
            elif found:
                technologies[key] = value.strip()
            elif find_lines(value, lines, whole_word=True):
                rejections.append(Rejection(field="technologies", reason="outside_entry_span"))
            else:
                rejections.append(Rejection(field="technologies", reason="not_in_source"))
        # Deterministic recall safety net for lines the model skipped.
        for line in span:
            for match in TECH_PATTERN.finditer(line.text):
                if is_common_word_use(match.group(), line.text):
                    continue
                name = CANONICAL[match.group().casefold()]
                technologies.setdefault(norm(name), name)

        highlights, labelled = group_details(span, skip)
        for name in labelled:
            technologies.setdefault(norm(name), name)
        result.append(
            Entry(
                kind=kind,
                subsection=subsection,
                title=title,
                organization=organization,
                location=location,
                dates=parse_dates(dates) if dates else None,
                description=" ".join(highlights) or None,
                highlights=highlights,
                technologies=list(technologies.values()),
                evidence=[line.id for line in span],
                origins=origins,
            )
        )
    return result, subheadings
