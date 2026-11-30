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
                ordered = sorted(lines, key=lambda item: (item.bbox[1], item.bbox[0]))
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
