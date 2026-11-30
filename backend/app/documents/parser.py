"""Deterministic text extraction, intentionally independent of HTTP and databases."""

import hashlib
from pathlib import Path
from typing import Literal

import pymupdf

from app.documents.models import (
    ParsedDocument,
    ParsedPage,
    ParsingLimits,
    PdfLink,
    TextBlock,
    TextLine,
)

ErrorCode = Literal[
    "empty_file",
    "file_too_large",
    "invalid_pdf",
    "encrypted_pdf",
    "too_many_pages",
    "too_much_text",
    "file_unreadable",
]


# One-to-one replacements only, so every character offset stays valid. TrueType CV
# templates commonly emit no-break spaces and soft hyphens (U+00AD) for visible '-',
# which silently broke phone patterns and LinkedIn URLs.
TEXT_NORMALIZATION = str.maketrans(
    {
        "\u00a0": " ",
        "\u2007": " ",
        "\u2009": " ",
        "\u200a": " ",
        "\u202f": " ",
        "\u00ad": "-",
    }
)


class PdfParsingError(ValueError):
    def __init__(self, code: ErrorCode, message: str) -> None:
        super().__init__(message)
        self.code = code


def parse_pdf_file(path: Path, limits: ParsingLimits | None = None) -> ParsedDocument:
    limits = limits or ParsingLimits()
    try:
        # Read at most limit + 1, even if the file grows after it is opened.
        with path.open("rb") as source:
            content = source.read(limits.max_bytes + 1)
    except OSError:
        raise PdfParsingError("file_unreadable", "Impossible de lire le fichier.") from None
    return parse_pdf(content, limits)


def parse_pdf(content: bytes, limits: ParsingLimits | None = None) -> ParsedDocument:
    limits = limits or ParsingLimits()
    if not content:
        raise PdfParsingError("empty_file", "Le fichier est vide.")
    if len(content) > limits.max_bytes:
        raise PdfParsingError("file_too_large", "Le fichier dépasse la taille autorisée.")
    # Strict baseline: reject leading junk rather than trusting a .pdf extension.
    if not content.startswith(b"%PDF-"):
        raise PdfParsingError("invalid_pdf", "Une signature PDF est requise.")

    try:
        with pymupdf.open(stream=content, filetype="pdf") as document:
            if document.needs_pass or document.is_encrypted:
                raise PdfParsingError(
                    "encrypted_pdf", "Les PDF protégés ne sont pas pris en charge."
                )
            if not document.is_pdf or document.page_count < 1:
                raise PdfParsingError("invalid_pdf", "Le document PDF ne contient aucune page.")
            if document.page_count > limits.max_pages:
                raise PdfParsingError(
                    "too_many_pages", "Le PDF dépasse le nombre de pages autorisé."
                )

            result = ParsedDocument(
                parser=f"pymupdf/{pymupdf.VersionBind}",
                document_sha256=hashlib.sha256(content).hexdigest(),
                page_count=document.page_count,
                character_count=0,
                pages=[],
                warnings=["pdf_repaired"] if document.is_repaired else [],
            )
            link_count = 0
            for page_index in range(document.page_count):
                page = document.load_page(page_index)
                blocks: list[TextBlock] = []
                # No rasterization or OCR; images are not extracted as text blocks.
                for raw in page.get_text("dict", sort=True, flags=pymupdf.TEXTFLAGS_TEXT)["blocks"]:
                    if raw["type"] != 0:
                        continue
                    text = ""
                    lines: list[TextLine] = []
                    for line in raw["lines"]:
                        value = "".join(str(span["text"]) for span in line["spans"]).translate(
                            TEXT_NORMALIZATION
                        )
                        if value.strip():
                            lines.append(
                                TextLine(
                                    start=len(text),
                                    end=len(text) + len(value),
                                    bbox=tuple(line["bbox"]),
                                    font_size=max(float(s["size"]) for s in line["spans"]),
                                    bold=any(int(s["flags"]) & 16 for s in line["spans"]),
                                )
                            )
                        text += value + "\n"
                    if not text.strip():
                        continue
                    result.character_count += len(text)
                    if result.character_count > limits.max_characters:
                        raise PdfParsingError(
                            "too_much_text", "Le texte extrait dépasse la limite."
                        )
                    blocks.append(
                        TextBlock(
                            id=f"p{page_index + 1}-b{len(blocks) + 1}",
                            bbox=tuple(raw["bbox"]),
                            text=text,
                            lines=lines,
                        )
                    )
                links: list[PdfLink] = []
                for raw_link in page.get_links():
                    uri = str(raw_link.get("uri", ""))
                    if not uri or uri.partition(":")[0].lower() not in {
                        "http",
                        "https",
                        "mailto",
                        "tel",
                    }:
                        continue
                    if link_count >= 200 or len(uri) > 2048:
                        if "links_truncated" not in result.warnings:
                            result.warnings.append("links_truncated")
                        continue
                    rectangle = raw_link["from"]
                    links.append(
                        PdfLink(
                            id=f"p{page_index + 1}-l{len(links) + 1}",
                            uri=uri,
                            bbox=(
                                float(rectangle.x0),
                                float(rectangle.y0),
                                float(rectangle.x1),
                                float(rectangle.y1),
                            ),
                        )
                    )
                    link_count += 1
                result.pages.append(
                    ParsedPage(
                        number=page_index + 1,
                        width=float(page.cropbox.width),
                        height=float(page.cropbox.height),
                        rotation=page.rotation,
                        text="".join(block.text for block in blocks),
                        blocks=blocks,
                        warnings=[] if blocks else ["no_extractable_text"],
                        links=links,
                    )
                )
            empty_pages = sum(not page.blocks for page in result.pages)
            if empty_pages == result.page_count:
                result.warnings.append("no_extractable_text")
            elif empty_pages:
                result.warnings.append("partial_text")
            return result
    except PdfParsingError:
        raise
    except (RuntimeError, ValueError) as error:
        # Never return parser internals or document content in application errors.
        raise PdfParsingError("invalid_pdf", "Le PDF ne peut pas être analysé.") from error
