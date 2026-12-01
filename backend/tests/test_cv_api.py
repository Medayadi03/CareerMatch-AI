"""Clean result and verification details of the same CV (synthetic data, fake model)."""

from typing import Any

import pymupdf
from fastapi.testclient import TestClient
from test_entry_details import LINES, Model

from app.core.config import Settings
from app.llm.gateway import LlmGateway
from app.llm.routing import CascadeRouter
from app.main import create_app


def cv_pdf() -> bytes:
    with pymupdf.open() as pdf:
        page, y = pdf.new_page(), 50.0
        for text, size, bold in LINES:
            page.insert_text((50, y), text, fontsize=size, fontname="hebo" if bold else "helv")
            y += size + 6
        return bytes(pdf.tobytes())


def client(settings: Settings | None = None) -> TestClient:
    app = create_app(settings)
    app.state.llm = CascadeRouter([LlmGateway(Model(), "fake")])
    return TestClient(app)


def extract(test: TestClient) -> dict[str, Any]:
    response = test.post(
        "/api/v1/cv/extract", files={"file": ("cv.pdf", cv_pdf(), "application/pdf")}
    )
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    body: dict[str, Any] = response.json()
    return body


def test_clean_result_has_one_object_per_experience() -> None:
    with client() as test:
        body = extract(test)
    assert body["candidate"] == {"ref": "candidate", "full_name": "Nadia Synthetique"}
    (section,) = body["sections"]
    assert (section["title"], section["type"]) == ("EXPERIENCE", "experience")
    assert section["items"] == [
        {
            "ref": "experience.0",
            "title": "Stagiaire en ingenierie IA, projet Orion",
            "organization": "Datalab",
            "location": "Sfax",
            "dates": {"text": "juin 2026 - sept. 2026", "start": "2026-06", "end": "2026-09"},
            "description": [
                "Amelioration de la generation de flux RPA pour tester des applications sur "
                "plusieurs appareils.",
                "Developpement d'un chatbot RAG a partir de la documentation du projet Orion.",
            ],
            "technologies": ["Python", "FastAPI", "LangChain", "Qdrant", "Ollama"],
        }
    ]
    # No line ids, origins or traces in the clean view.
    assert "evidence" not in str(body) and "origins" not in str(body)


def test_details_of_one_item_show_sources_origins_and_trace() -> None:
    with client() as test:
        body = extract(test)
        url = str(body["details_url"])
        item = test.get(url, params={"ref": "experience.0"}).json()["item"]
        overview = test.get(url).json()
        assert test.get(url, params={"ref": "experience.9"}).status_code == 404
        assert test.get("/api/v1/cv/unknown/details").status_code == 404
    assert item["section_ref"] == "section.0"
    assert item["origins"] == {
        "dates": "rule",
        "title": "llm",
        "organization": "llm",
        "location": "llm",
    }
    assert [line["text"] for line in item["source_lines"]][:2] == [
        "Stagiaire en ingenierie IA, projet Orion | Datalab, Sfax",
        "juin 2026 - sept. 2026",
    ]
    assert len(item["source_lines"][0]["bbox"]) == 4
    assert item["section_trace"]["strategy"] == "llm"
    assert [s["type"] for s in overview["sections"]] == ["experience"]
    assert overview["totals"]["llm_calls"] >= 1


def test_store_disabled_means_details_are_not_kept() -> None:
    with client(Settings(result_store_entries=0)) as test:
        url = str(extract(test)["details_url"])
        assert test.get(url).status_code == 404
