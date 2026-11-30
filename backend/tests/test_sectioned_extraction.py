"""Sectioned extraction with a scripted model: checks verification logic, not model accuracy."""

import json

import pymupdf
import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.documents.layout import inspect_layout
from app.documents.models import ParsedDocument
from app.documents.parser import parse_pdf
from app.extraction.extractor import extract_with_llm
from app.extraction.grounding import cefr_level, find_lines, parse_dates
from app.extraction.segmenter import segment
from app.llm.gateway import LlmGateway
from app.llm.providers import ProviderError
from app.llm.types import Completion, CompletionRequest
from app.main import create_app

LINES = [
    ("Lina Synthetique", 18, True),
    ("Etudiante ingenieure - recherche un stage PFE en data", 10, False),
    ("Sfax, Tunisie | lina@example.com | +216 11 222 333", 9, False),
    ("EXPERIENCES", 12, True),
    ("Stagiaire Data - Acme Corp, Tunis      Juin 2024 - Aout 2024", 10, True),
    ("- Pipeline ETL avec Airflow et PostgreSQL", 9, False),
    ("Developpeur web - Beta Studio      Juillet 2023", 10, True),
    ("- Site vitrine en React", 9, False),
    ("REALISATIONS MARQUANTES", 12, True),
    ("Assistant RAG", 10, True),
    ("Technologies : LangChain, FAISS", 9, False),
    ("COMPETENCES", 12, True),
    ("Langages : Python, SQL", 9, False),
    ("Notions : Rust (en cours)", 9, False),
    ("LANGUES", 12, True),
    ("Anglais : B2 | Arabe : langue maternelle", 9, False),
]


def synthetic_cv() -> ParsedDocument:
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        y = 50.0
        for text, size, bold in LINES:
            page.insert_text((50, y), text, fontsize=size, fontname="hebo" if bold else "helv")
            y += size + 6
        return parse_pdf(pdf.tobytes())


def label(line: int, kind: str, **fields: object) -> dict[str, object]:
    base: dict[str, object] = {
        "line": line,
        "type": kind,
        "title": None,
        "organization": None,
        "location": None,
        "dates": None,
        "technologies": [],
    }
    return base | fields


# Keyed by a phrase unique to each task prompt or by section content.
RESPONSES: dict[str, dict[str, object]] = {
    "top lines": {
        "full_name": "Lina Synthetique",
        "headline": "Etudiante ingenieure",
        "location": "Sfax, Tunisie",
        "target_role": "stage PFE en data",
        "presentation_start": None,
    },
    "Stagiaire Data": {
        "lines": [
            # Whole title line copied + organization omitted: code must clean and backfill.
            label(1, "new_item", title="Stagiaire Data - Acme Corp, Tunis"),
            # Hallucinated technology and one borrowed from the next item.
            label(2, "detail", technologies=["Airflow", "Kubernetes", "React"]),
            label(3, "new_item", title="Developpeur web", organization="Beta Studio"),
            label(4, "detail", technologies=["React"]),
        ]
    },
    "not a standard CV heading": {"kind": "projects"},
    "Assistant RAG": {
        "lines": [
            label(1, "new_item", title="Assistant RAG"),
            label(2, "detail", technologies=["LangChain", "FAISS", "Lang"]),
        ]
    },
    "individual skill": {
        "subheadings": [],
        "items": [
            {"name": "Python", "assertion": "claimed"},
            {"name": "SQL", "assertion": "claimed"},
            {"name": "Rust", "assertion": "claimed"},
            {"name": "Go", "assertion": "claimed"},
        ],
    },
    "spoken language": {
        "items": [
            {"name": "Anglais", "level": "B2"},
            {"name": "Arabe", "level": "langue maternelle"},
        ]
    },
}


class FakeProvider:
    name = "fake"

    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.calls = 0

    def complete(self, request: CompletionRequest) -> Completion:
        self.calls += 1
        if self.fail:
            raise ProviderError("provider_unreachable_or_timeout")
        user = request.messages[1].content
        # Static prompt style: the system prompt is shared, the task is the first user line.
        task = user.split("\n", 1)[0].removeprefix("TASK: ").split(" ")[0]
        key = {
            "identity": "top lines",
            "skills": "individual skill",
            "languages": "spoken language",
            "classify": "not a standard CV heading",
        }.get(task)
        if task == "entries":
            key = next(k for k in ("Stagiaire Data", "Assistant RAG") if k in user)
        if key is None:
            raise AssertionError("unexpected prompt")
        return Completion(content=json.dumps(RESPONSES[key]), prompt_tokens=50)


@pytest.fixture(scope="module")
def document() -> ParsedDocument:
    return synthetic_cv()


def test_segmentation_uses_headings_and_flags_unknown_ones(document: ParsedDocument) -> None:
    sections = segment(inspect_layout(document))
    assert [s.kind for s in sections] == [
        "header",
        "experience",
        "unknown",
        "skills",
        "languages",
    ]
    # A labelled 'Technologies :' line inside an entry section does not open a section.
    assert len(sections[2].lines) == 2


def test_values_are_verified_and_relationships_computed_by_code(document: ParsedDocument) -> None:
    result = extract_with_llm(document, LlmGateway(FakeProvider(), "fake"))
    profile = result.profile
    assert result.status == "completed"
    assert profile.identity.full_name == "Lina Synthetique"
    assert [c.kind for c in profile.contacts] == ["email", "phone"]

    internship, job = profile.experience
    assert (internship.title, internship.organization) == ("Stagiaire Data", "Acme Corp")
    assert internship.origins == {"dates": "rule", "title": "rule", "organization": "rule"}
    assert internship.dates is not None
    assert (internship.dates.start, internship.dates.end) == ("2024-06", "2024-08")
    # Kubernetes is absent from the CV; React belongs to the next item.
    assert internship.technologies == ["Airflow", "PostgreSQL"]
    assert internship.highlights == ["Pipeline ETL avec Airflow et PostgreSQL"]
    assert (job.title, job.organization, job.technologies) == (
        "Developpeur web",
        "Beta Studio",
        ["React"],
    )
    experience_trace = result.sections[1]
    assert {(r.field, r.reason) for r in experience_trace.rejections} == {
        ("technologies", "not_in_source"),
        ("technologies", "outside_entry_span"),
    }

    # Unknown heading routed through a classification call, then extracted as projects.
    assert result.sections[2].strategy == "llm_classify_then_extract"
    (project,) = profile.projects
    assert project.title == "Assistant RAG"
    assert project.technologies == ["LangChain", "FAISS"]  # 'Lang' is a fragment

    skills = {s.name: s for s in profile.skills}
    assert set(skills) == {"Python", "SQL", "Rust"}  # 'Go' is not in the source
    assert skills["Python"].category == "Langages"
    assert skills["Rust"].assertion == "learning"  # deterministic cue overrides the model
    assert [(lang.name, lang.cefr) for lang in profile.languages] == [
        ("Anglais", "B2"),
        ("Arabe", "native"),
    ]


def test_cache_removes_all_provider_calls_on_repeat(document: ParsedDocument) -> None:
    provider = FakeProvider()
    gateway = LlmGateway(provider, "fake")
    first = extract_with_llm(document, gateway)
    calls = provider.calls
    second = extract_with_llm(document, gateway)
    assert provider.calls == calls
    assert second.totals.cache_hits == second.totals.llm_calls == first.totals.llm_calls
    assert second.profile == first.profile


def test_unavailable_model_keeps_raw_sections(document: ParsedDocument) -> None:
    result = extract_with_llm(document, LlmGateway(FakeProvider(fail=True), "fake"))
    assert result.status == "unavailable"
    assert result.profile.experience == []
    assert {s.kind for s in result.profile.other_sections} >= {"experience", "skills"}
    assert result.profile.contacts  # rules-only parts still work


@pytest.mark.parametrize(
    ("raw", "start", "end", "current"),
    [
        ("Juin 2024 – Août 2024", "2024-06", "2024-08", False),
        ("Sept. 2023 - présent", "2023-09", None, True),
        ("09/2021 – 06/2023", "2021-09", "2023-06", False),
        ("2022 – 2025", "2022", "2025", False),
        ("Juillet 2023", "2023-07", "2023-07", False),
    ],
)
def test_dates_are_normalized_by_code(raw: str, start: str, end: str | None, current: bool) -> None:
    parsed = parse_dates(raw)
    assert (parsed.start, parsed.end, parsed.is_current) == (start, end, current)


def test_cefr_mapping_is_explicit_only() -> None:
    assert cefr_level("courant (C1)") == "C1"
    assert cefr_level("langue maternelle") == "native"
    assert cefr_level("courant") is None


def test_whole_word_grounding_rejects_fragments(document: ParsedDocument) -> None:
    lines = segment(inspect_layout(document))[1].lines
    assert find_lines("Airflow", lines, whole_word=True) == [1]
    assert find_lines("Air", lines, whole_word=True) == []


def test_api_llm_mode_uses_the_shared_gateway(tmp_path: object) -> None:
    app = create_app(Settings(app_env="test"))
    provider = FakeProvider()
    app.state.llm = LlmGateway(provider, "fake")
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        y = 50.0
        for text, size, bold in LINES:
            page.insert_text((50, y), text, fontsize=size, fontname="hebo" if bold else "helv")
            y += size + 6
        content = pdf.tobytes()
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/documents/analyze?mode=llm",
            files={"file": ("cv.pdf", content, "application/pdf")},
        )
    assert response.status_code == 200
    body = response.json()
    assert body["extraction"]["status"] == "completed"
    assert body["extraction"]["profile"]["experience"][0]["organization"] == "Acme Corp"
    assert provider.calls > 0
