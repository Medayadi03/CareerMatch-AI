import pytest

from app.documents.models import ParsedDocument, ParsedPage, TextBlock
from app.documents.pipeline import analyze_document
from app.documents.quality import QualityPolicy, assess_quality
from app.documents.structured import extract_structure, validate_evidence


def document_from_text(*texts: str) -> ParsedDocument:
    return ParsedDocument(
        parser="fixture/1",
        document_sha256="a" * 64,
        page_count=len(texts),
        character_count=sum(map(len, texts)),
        warnings=[],
        pages=[
            ParsedPage(
                number=i,
                width=595,
                height=842,
                rotation=0,
                text=text,
                warnings=[],
                blocks=[TextBlock(id=f"p{i}-b1", bbox=(0, 0, 100, 100), text=text)],
            )
            for i, text in enumerate(texts, start=1)
        ],
    )


def test_quality_flags_and_preserves_source() -> None:
    document = document_from_text("Python\ufffd\x00")
    before = document.model_dump()
    report = assess_quality(document)
    assert report.status == "review"
    assert {issue.code for issue in report.issues} == {
        "sparse_text",
        "replacement_characters",
        "control_characters",
    }
    assert report.pages[0].replacement_characters == 1
    assert report.pages[0].control_characters == 1
    assert document.model_dump() == before


def test_quality_policy_boundary() -> None:
    doc = document_from_text("abcde")
    assert assess_quality(doc, QualityPolicy(min_alphanumeric_per_page=5)).status == "ready"
    assert assess_quality(doc, QualityPolicy(min_alphanumeric_per_page=6)).status == "review"


def test_quality_partial_and_repaired() -> None:
    doc = document_from_text("Texte exploitable " * 8, "")
    doc.warnings.append("pdf_repaired")
    report = assess_quality(doc)
    assert report.status == "review"
    assert {(item.code, item.page) for item in report.issues} == {
        ("empty_page", 2),
        ("pdf_repaired", None),
    }


@pytest.mark.parametrize("text", ["", "   \n", "\ufffd\ufffd", "---"])
def test_unusable_text_blocks_extraction(text: str) -> None:
    result = analyze_document(document_from_text(text))
    assert result.quality.status == "unusable"
    assert result.structure is None
    assert result.extraction_status == "blocked"


def test_french_sections_inline_headings_and_offsets() -> None:
    text = (
        "  COMPÉTENCES : Python, SQL\r\nEXPÉRIENCES PROFESSIONNELLES\n"
        "Stage API, société fictive, 2024\nFORMATIONS\nDiplôme fictif 2025\n"
        "PROJETS\nAPI FastAPI\n"
    )
    doc = document_from_text(text)
    result = extract_structure(doc)
    assert [(p.section, p.evidence.quote) for p in result.passages] == [
        ("skills", "Python, SQL"),
        ("experience", "Stage API, société fictive, 2024"),
        ("education", "Diplôme fictif 2025"),
        ("projects", "API FastAPI"),
    ]
    assert {m.technology for m in result.technology_mentions} == {"Python", "SQL", "FastAPI"}
    for passage in result.passages:
        span = passage.evidence
        assert text[span.start : span.end] == span.quote


def test_english_sections_and_unknown_text_are_preserved() -> None:
    result = extract_structure(
        document_from_text(
            "Candidate example\nWork Experience\nBackend internship\nEducation\nMSc example\n"
            "Projects\nAPI project\nLanguages\nEnglish\n",
            "Continuation without heading\n",
        )
    )
    assert [p.section for p in result.passages] == [
        "unclassified",
        "experience",
        "education",
        "projects",
        "languages",
        "unclassified",
    ]
    assert result.passages[-1].evidence.page == 2


def test_mentions_do_not_claim_mastery_or_infer_negation() -> None:
    result = extract_structure(
        document_from_text(
            "Compétences\nJe ne connais pas Docker. Je souhaite apprendre Python.\n",
        )
    )
    assert {m.technology for m in result.technology_mentions} == {"Docker", "Python"}
    assert all(m.interpretation == "mention_only" for m in result.technology_mentions)
    assert "ne connais pas" in result.technology_mentions[0].context.quote


def test_technology_boundaries_and_special_characters() -> None:
    result = extract_structure(
        document_from_text(
            "Skills\nJavaScript TypeScript C++ C# .NET Node.js\nNoSQL GitHub Pythonic\nSQL\n",
        )
    )
    assert [m.technology for m in result.technology_mentions] == [
        "JavaScript",
        "TypeScript",
        "C++",
        "C#",
        ".NET",
        "Node.js",
        "SQL",
    ]
    assert result.technology_mentions[-1].section == "skills"


def test_no_heading_does_not_invent_a_section() -> None:
    result = extract_structure(document_from_text("J'ai construit une API Python."))
    assert result.passages[0].section == "unclassified"
    assert "no_recognized_headings" in result.warnings


def test_tampered_quote_rejected() -> None:
    doc = document_from_text("Skills\nPython\n")
    result = extract_structure(doc)
    result.technology_mentions[0].evidence.quote = "Expert Python"
    with pytest.raises(ValueError, match="Evidence"):
        validate_evidence(result, doc)


def test_wrong_document_rejected() -> None:
    doc = document_from_text("Skills\nPython\n")
    result = extract_structure(doc)
    result.document_sha256 = "b" * 64
    with pytest.raises(ValueError, match="identity"):
        validate_evidence(result, doc)


def test_pipeline_requires_review_even_when_quality_is_ready() -> None:
    result = analyze_document(document_from_text("Projects\nProjet FastAPI détaillé " * 10))
    assert result.quality.status == "ready"
    assert result.structure is not None
    assert result.extraction_status == "review_required"
