"""Observable extraction signals, not a confidence score or a factual verifier."""

from typing import Literal

from pydantic import BaseModel, Field

from app.documents.models import ParsedDocument

IssueCode = Literal[
    "empty_page", "sparse_text", "replacement_characters", "control_characters", "pdf_repaired"
]


class QualityPolicy(BaseModel):
    min_alphanumeric_per_page: int = Field(default=40, ge=0)


class QualityIssue(BaseModel):
    code: IssueCode
    page: int | None = None


class PageQuality(BaseModel):
    page: int
    characters: int
    alphanumeric: int
    replacement_characters: int
    control_characters: int


class QualityReport(BaseModel):
    version: Literal["rules-v1"] = "rules-v1"
    status: Literal["ready", "review", "unusable"]
    policy: QualityPolicy
    pages: list[PageQuality]
    issues: list[QualityIssue]


def assess_quality(document: ParsedDocument, policy: QualityPolicy | None = None) -> QualityReport:
    policy = policy or QualityPolicy()
    issues: list[QualityIssue] = []
    pages: list[PageQuality] = []
    for page in document.pages:
        text = page.text
        metrics = PageQuality(
            page=page.number,
            characters=len(text),
            alphanumeric=sum(char.isalnum() for char in text),
            replacement_characters=text.count("\ufffd"),
            control_characters=sum(not char.isprintable() and not char.isspace() for char in text),
        )
        pages.append(metrics)
        if not text.strip():
            issues.append(QualityIssue(code="empty_page", page=page.number))
        elif metrics.alphanumeric < policy.min_alphanumeric_per_page:
            issues.append(QualityIssue(code="sparse_text", page=page.number))
        if metrics.replacement_characters:
            issues.append(QualityIssue(code="replacement_characters", page=page.number))
        if metrics.control_characters:
            issues.append(QualityIssue(code="control_characters", page=page.number))
    if "pdf_repaired" in document.warnings:
        issues.append(QualityIssue(code="pdf_repaired"))
    status: Literal["ready", "review", "unusable"] = "review" if issues else "ready"
    if not any(page.alphanumeric for page in pages):
        status = "unusable"
    return QualityReport(status=status, policy=policy, pages=pages, issues=issues)
