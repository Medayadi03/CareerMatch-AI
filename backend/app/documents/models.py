from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ParsingLimits(BaseModel):
    model_config = ConfigDict(frozen=True)

    max_bytes: int = Field(default=10 * 1024 * 1024, gt=0)
    max_pages: int = Field(default=20, gt=0)
    max_characters: int = Field(default=200_000, gt=0)


class TextLine(BaseModel):
    start: int = Field(ge=0)
    end: int = Field(ge=0)
    bbox: tuple[float, float, float, float]
    font_size: float = 0
    bold: bool = False


class TextBlock(BaseModel):
    id: str
    bbox: tuple[float, float, float, float]
    text: str
    lines: list[TextLine] = Field(default_factory=list)


class PdfLink(BaseModel):
    id: str
    uri: str
    bbox: tuple[float, float, float, float]


class ParsedPage(BaseModel):
    number: int = Field(ge=1)
    width: float
    height: float
    rotation: int
    text: str
    blocks: list[TextBlock]
    warnings: list[Literal["no_extractable_text"]]
    links: list[PdfLink] = Field(default_factory=list)


class ParsedDocument(BaseModel):
    schema_version: Literal["1.2"] = "1.2"
    parser: str
    document_sha256: str
    page_count: int
    character_count: int
    pages: list[ParsedPage]
    warnings: list[
        Literal["pdf_repaired", "no_extractable_text", "partial_text", "links_truncated"]
    ]
