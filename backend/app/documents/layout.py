"""Inspect line geometry before interpreting sections. No text or source is rewritten."""

from statistics import median
from typing import Literal

from pydantic import BaseModel, Field

from app.documents.models import ParsedDocument, TextLine


class LayoutLine(TextLine):
    id: str = ""
    page: int
    block_id: str
    text: str
    column: int = 0
    band: int = 0
    exact_geometry: bool = True


class PageLayout(BaseModel):
    page: int
    columns: Literal[1, 2]
    gutter_x: float | None = None
    body_font_size: float
    lines: list[LayoutLine]
    ordered_text: str = ""
    warnings: list[str] = Field(default_factory=list)


class DocumentLayout(BaseModel):
    method: Literal["geometry-rules-v1"] = "geometry-rules-v1"
    pages: list[PageLayout]
    review_required: Literal[True] = True


def _same_row(a: LayoutLine, b: LayoutLine) -> bool:
    """Vertical centres closer than half the smaller line height."""
    centre_a, centre_b = (a.bbox[1] + a.bbox[3]) / 2, (b.bbox[1] + b.bbox[3]) / 2
    height = min(a.bbox[3] - a.bbox[1], b.bbox[3] - b.bbox[1])
    return abs(centre_a - centre_b) <= height / 2


def _right_aligned_fields(right: list[LayoutLine], left: list[LayoutLine]) -> bool:
    """Dates/cities pushed to the right margin of an entry row are not a second column.

    Observed: 'Title ........ Sept. 2023 - present' written as two text blocks made the date
    strip a 'column', read after the whole page (dates landed in the skills section). A real
    column has its own rows and longer text; these fields are short and each sits on the row
    of a left-hand line.
    """
    attached = [
        line
        for line in right
        if len(line.text.split()) <= 6 and any(_same_row(line, other) for other in left)
    ]
    return len(attached) >= 0.8 * len(right)


def reading_order(lines: list[LayoutLine]) -> list[LayoutLine]:
    """Top to bottom by visual row, left to right inside a row (title before its date)."""
    rows: list[list[LayoutLine]] = []
    for line in sorted(lines, key=lambda item: (item.bbox[1] + item.bbox[3]) / 2):
        if rows and _same_row(rows[-1][0], line):
            rows[-1].append(line)
        else:
            rows.append([line])
    return [line for row in rows for line in sorted(row, key=lambda item: item.bbox[0])]


def detect_gutter(lines: list[LayoutLine], width: float) -> float | None:
    starts = sorted({round(line.bbox[0], 1) for line in lines})
    candidates = sorted(
        zip(starts, starts[1:], strict=False), key=lambda p: p[1] - p[0], reverse=True
    )
    for a, b in candidates:
        if b - a < width * 0.22:
            continue
        left = [line for line in lines if line.bbox[0] <= a and line.bbox[2] < b - 12]
        right = [line for line in lines if line.bbox[0] >= b]
        if len(left) < 2 or len(right) < 2:
            continue
        if max(min(item.bbox[1] for item in left), min(item.bbox[1] for item in right)) >= min(
            max(item.bbox[3] for item in left), max(item.bbox[3] for item in right)
        ):
            continue
        if _right_aligned_fields(right, [line for line in lines if line.bbox[0] < b]):
            continue
        return (max(line.bbox[2] for line in left) + b) / 2
    return None


def inspect_layout(document: ParsedDocument) -> DocumentLayout:
    pages: list[PageLayout] = []
    for page in document.pages:
        lines: list[LayoutLine] = []
        for block in page.blocks:
            if block.lines:
                for line in block.lines:
                    lines.append(
                        LayoutLine(
                            **line.model_dump(),
                            page=page.number,
                            block_id=block.id,
                            text=block.text[line.start : line.end],
                        )
                    )
            else:
                # Older JSON and hand-written fixtures have no line typography.
                offset = 0
                for text in block.text.splitlines(keepends=True):
                    value = text.rstrip("\r\n")
                    if value.strip():
                        lines.append(
                            LayoutLine(
                                page=page.number,
                                block_id=block.id,
                                text=value,
                                start=offset,
                                end=offset + len(value),
                                bbox=block.bbox,
                                exact_geometry=False,
                            )
                        )
                    offset += len(text)
        exact = all(line.exact_geometry for line in lines)
        gutter = detect_gutter(lines, page.width) if exact else None
        font_sizes = [line.font_size for line in lines if line.font_size > 0]
        warnings = [] if exact else ["line_geometry_unavailable"]
        if page.rotation:
            warnings.append("rotated_layout_requires_review")
        ordered: list[LayoutLine] = []
        if gutter is None:
            ordered = lines  # PDF block order remains stable for legacy fixtures.
            if exact:
                ordered = reading_order(lines)
        else:
            spanning = sorted(
                [item for item in lines if item.bbox[0] < gutter < item.bbox[2]],
                key=lambda item: (item.bbox[1], item.bbox[0]),
            )
            remaining = [item for item in lines if item not in spanning]
            band = 0
            for barrier in spanning:
                before = [item for item in remaining if item.bbox[1] < barrier.bbox[1]]
                remaining = [item for item in remaining if item not in before]
                for line in before:
                    line.column = int(line.bbox[0] >= gutter)
                    line.band = band
                ordered.extend(
                    sorted(before, key=lambda item: (item.column, item.bbox[1], item.bbox[0]))
                )
                barrier.column, barrier.band = -1, band
                ordered.append(barrier)
                band += 1
            for line in remaining:
                line.column = int(line.bbox[0] >= gutter)
                line.band = band
            ordered.extend(
                sorted(remaining, key=lambda item: (item.column, item.bbox[1], item.bbox[0]))
            )
            warnings.append("two_column_order_inferred")
        for index, line in enumerate(ordered, 1):
            line.id = f"p{page.number}-l{index}"
        pages.append(
            PageLayout(
                page=page.number,
                columns=2 if gutter else 1,
                gutter_x=gutter,
                body_font_size=median(font_sizes) if font_sizes else 0,
                lines=ordered,
                ordered_text="\n".join(line.text for line in ordered),
                warnings=warnings,
            )
        )
    return DocumentLayout(pages=pages)
