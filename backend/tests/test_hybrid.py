import json

import pymupdf
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.core.config import Settings
from app.documents.hybrid import (
    HybridUnavailable,
    OllamaLlm,
    SpacyNer,
    extract_hybrid,
    generation_schema,
    ground_candidates,
)
from app.documents.hybrid_models import CandidateExtraction, NerEntity
from app.documents.models import ParsedDocument
from app.documents.parser import parse_pdf
from app.documents.pipeline import analyze_document
from app.main import create_app


def document() -> ParsedDocument:
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        page.insert_text(
            (72, 72), "Projet Atlas\nPython utilise pour une API.\nJe souhaite apprendre Rust."
        )
        return parse_pdf(pdf.tobytes())


def proposal(
    value: str = "Python", quote: str = "Python utilise pour une API.", block_id: str = "p1-b1"
) -> CandidateExtraction:
    return CandidateExtraction.model_validate(
        {
            "sections": [
                {
                    "section": "projects",
                    "facts": [
                        {
                            "field": "technology",
                            "value": value,
                            "block_id": block_id,
                            "quote": quote,
                            "assertion": "used",
                        }
                    ],
                }
            ]
        }
    )


class EmptyNer:
    def extract(self, document: ParsedDocument) -> list[NerEntity]:
        return []


class FakeLlm:
    def extract(self, document: ParsedDocument, entities: list[NerEntity]) -> CandidateExtraction:
        return proposal()


class BrokenLlm:
    def extract(self, document: ParsedDocument, entities: list[NerEntity]) -> CandidateExtraction:
        raise HybridUnavailable("model_unavailable_or_invalid_output")


def test_grounding_computes_offsets_and_keeps_relations_unverified() -> None:
    doc = document()
    sections, rejected = ground_candidates(doc, proposal())
    assert rejected == 0
    fact = sections[0].facts[0]
    assert fact.review_required
    assert doc.pages[0].blocks[0].text[fact.source.start : fact.source.end] == fact.quote
    assert sections[0].relationship_status == "model_proposed_requires_review"


@pytest.mark.parametrize(
    ("value", "quote", "block_id"),
    [
        ("Java", "Python utilise pour une API.", "p1-b1"),
        ("Python", "Python invente", "p1-b1"),
        ("Python", "Python utilise pour une API.", "p9-b1"),
        (" ", "Python utilise pour une API.", "p1-b1"),
    ],
)
def test_rejects_unsupported_facts(value: str, quote: str, block_id: str) -> None:
    sections, rejected = ground_candidates(document(), proposal(value, quote, block_id))
    assert not sections
    assert rejected == 1


def test_ambiguous_quote_is_rejected() -> None:
    doc = document()
    doc.pages[0].blocks[0].text = "Python Python"
    assert ground_candidates(doc, proposal(quote="Python")) == ([], 1)


def test_strict_schema_rejects_extra_fields_and_unknown_assertion() -> None:
    payload = proposal().model_dump()
    payload["invented"] = True
    with pytest.raises(ValidationError):
        CandidateExtraction.model_validate(payload)


def test_desired_skill_keeps_its_intent() -> None:
    candidate = proposal("Rust", "Je souhaite apprendre Rust.")
    candidate.sections[0].facts[0].assertion = "desired"
    sections, _ = ground_candidates(document(), candidate)
    assert sections[0].facts[0].assertion == "desired"


def test_pipeline_reports_success_failure_and_input_limit() -> None:
    doc = document()
    report = extract_hybrid(doc, Settings(), ner=EmptyNer(), llm=FakeLlm())
    assert report.status == "review_required"
    assert report.sections[0].facts[0].value == "Python"
    report = extract_hybrid(doc, Settings(), ner=EmptyNer(), llm=BrokenLlm())
    assert report.status == "unavailable"
    assert not report.sections
    report = extract_hybrid(doc, Settings(hybrid_max_characters=1), ner=EmptyNer(), llm=FakeLlm())
    assert report.status == "input_too_long"
    assert not report.entities
    assert analyze_document(doc).hybrid is None


def test_unusable_pdf_skips_models() -> None:
    doc = document()
    doc.pages[0].blocks = []
    doc.pages[0].text = ""
    analysis = analyze_document(doc, hybrid_settings=Settings())
    assert analysis.hybrid is None
    assert analysis.extraction_status == "blocked"


def test_local_endpoint_only() -> None:
    for url in ["https://example.com", "http://127.0.0.1:11434@evil.test", "http://localhost:9999"]:
        with pytest.raises(ValidationError):
            Settings(ollama_url=url)


def test_swagger_exposes_explicit_mode() -> None:
    with TestClient(create_app()) as client:
        operation = client.get("/openapi.json").json()["paths"]["/api/v1/documents/analyze"]["post"]
        mode = next(p for p in operation["parameters"] if p["name"] == "mode")
        assert mode["schema"]["enum"] == ["rules", "hybrid", "llm"]
        assert mode["schema"]["default"] == "rules"


def test_real_ner_spans_match_source() -> None:
    doc = document()
    doc.pages[0].blocks[0].text = "Je travaille à Paris."
    entities = SpacyNer("fr_core_news_sm").extract(doc)
    assert any(entity.value == "Paris" for entity in entities)
    for entity in entities:
        block = next(b for p in doc.pages for b in p.blocks if b.id == entity.source.reference_id)
        assert entity.value == block.text[entity.source.start : entity.source.end]


def test_ollama_schema_and_invalid_response(monkeypatch: pytest.MonkeyPatch) -> None:
    from io import BytesIO
    from urllib.request import Request

    class Opener:
        response: bytes = json.dumps(
            {
                "done": True,
                "done_reason": "stop",
                "message": {"content": proposal().model_dump_json()},
            }
        ).encode()

        def open(self, request: Request, timeout: float) -> BytesIO:
            assert isinstance(request.data, bytes)
            body = json.loads(request.data)
            assert body["format"]["additionalProperties"] is False
            assert "maxLength" not in json.dumps(body["format"])
            assert "maxItems" not in json.dumps(body["format"])
            assert body["think"] is False
            assert body["stream"] is False
            assert "tools" not in body
            return BytesIO(self.response)

    opener = Opener()
    monkeypatch.setattr("app.documents.hybrid.build_opener", lambda *args: opener)
    assert OllamaLlm(Settings()).extract(document(), []).sections
    for raw in [b"not json", b"[]", b'{"done":false}', b"x" * 1_000_001]:
        opener.response = raw
        with pytest.raises(HybridUnavailable):
            OllamaLlm(Settings()).extract(document(), [])


def test_generation_bounds_are_still_enforced_by_response_validation() -> None:
    schema = generation_schema()
    assert "maxLength" not in json.dumps(schema)
    assert "maxItems" not in json.dumps(schema)
    assert "maxLength" in json.dumps(CandidateExtraction.model_json_schema())
    data = proposal().model_dump()
    data["sections"][0]["facts"][0]["quote"] = "x" * 4001
    with pytest.raises(ValidationError):
        CandidateExtraction.model_validate(data)
    data = proposal().model_dump()
    data["sections"] *= 101
    with pytest.raises(ValidationError):
        CandidateExtraction.model_validate(data)
