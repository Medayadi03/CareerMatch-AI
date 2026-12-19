"""Pages of a subject document without text (a scan): read by OCR, then laid out like the
others so titles and subjects are found the same way (sizes, labels, offer sections).

The OCR text is untrusted and may hold misreads: technology names are corrected only when
one classic confusion gives back a known name (app/documents/ocr.py, as for screenshots),
and the document says which pages were read by OCR and how confident Tesseract was.
"""

from app.documents.layout import DocumentLayout, LayoutLine, PageLayout, reading_order
from app.documents.models import ParsedDocument
from app.documents.ocr import fix_ocr_text
from app.documents.pdf_ocr import OcrLine, PdfOcrOutput
from app.offers.verification import closest_technology, technology_lexicon

MIN_PAGE_CHARACTERS = 20  # a page with less text than this is a scan (or blank)


def scanned_pages(document: ParsedDocument) -> list[int]:
    return [p.number for p in document.pages if len(p.text.strip()) < MIN_PAGE_CHARACTERS]


def _line(item: OcrLine, number: int, lexicon: dict[str, str]) -> tuple[LayoutLine, list[str]]:
    text, corrections = fix_ocr_text(item.text, lexicon, closest_technology)
    line = LayoutLine(
        id=f"p{item.page}-l{number}",
        page=item.page,
        block_id="ocr",
        text=text,
        start=0,
        end=len(text),
        bbox=item.bbox,
        # Whole points: Tesseract's boxes vary by a few tenths from line to line.
        font_size=float(round(item.font_size)),
        bold=False,
    )
    return line, corrections


def with_ocr(layout: DocumentLayout, ocr: PdfOcrOutput) -> tuple[DocumentLayout, list[str]]:
    """The layout with every OCR-read page replaced by its OCR lines; the corrections made."""
    lexicon = technology_lexicon()
    corrections: list[str] = []
    by_page: dict[int, list[LayoutLine]] = {}
    for item in ocr.lines:
        if not item.text.strip():
            continue
        line, fixed = _line(item, len(by_page.get(item.page, [])) + 1, lexicon)
        corrections.extend(fixed)
        by_page.setdefault(item.page, []).append(line)
    pages: list[PageLayout] = []
    for page in layout.pages:
        lines = by_page.get(page.page)
        if lines is None:
            pages.append(page)
            continue
        ordered = reading_order(lines)
        for index, line in enumerate(ordered, 1):
            line.id = f"p{page.page}-l{index}"
        sizes = sorted(line.font_size for line in ordered)
        pages.append(
            PageLayout(
                page=page.page,
                columns=1,
                body_font_size=sizes[len(sizes) // 2],
                lines=ordered,
                ordered_text="\n".join(line.text for line in ordered),
                warnings=["read_by_ocr"],
            )
        )
    return layout.model_copy(update={"pages": pages}), list(dict.fromkeys(corrections))
