"""Wrapped bullets, dates below the title and labelled technology lines -> one entry."""

import json

import pymupdf

from app.documents.parser import parse_pdf
from app.extraction.extractor import extract_with_llm
from app.llm.gateway import LlmGateway
from app.llm.types import Completion, CompletionRequest

LINES = [
    ("Nadia Synthetique", 18, True),
    ("Etudiante en ingenierie de l'IA | Stage PFE", 10, False),
    ("EXPERIENCE", 12, True),
    ("Stagiaire en ingenierie IA, projet Orion | Datalab, Sfax", 10, True),
    ("juin 2026 - sept. 2026", 9, False),
    (
        "• Amelioration de la generation de flux RPA pour tester des applications sur plusieurs",
        9,
        False,
    ),
    ("appareils.", 9, False),
    ("• Developpement d'un chatbot RAG a partir de la documentation du projet", 9, False),
    ("Orion.", 9, False),
    ("• Technologies : Python, FastAPI, LangChain, Qdrant, Ollama.", 9, False),
]


def label(line: int, kind: str, **fields: object) -> dict[str, object]:
    empty = {"title": None, "organization": None, "location": None, "dates": None}
    return {"line": line, "type": kind, **empty, "technologies": [], **fields}


class Model:
    name = "fake"

    def complete(self, request: CompletionRequest) -> Completion:
        task = request.messages[1].content.split("\n", 1)[0]
        body: dict[str, object]
        if task.startswith("TASK: identity"):
            body = {
                "full_name": "Nadia Synthetique",
                "headline": None,
                "location": None,
                "target_role": None,
                "presentation_start": None,
            }
        else:
            # The model only marks the title line; the code builds everything else.
            body = {
                "lines": [
                    label(
                        1,
                        "new_item",
                        title="Stagiaire en ingenierie IA, projet Orion",
                        organization="Datalab",
                        location="Sfax",
                    ),
                    *(label(n, "detail") for n in range(2, 8)),
                ]
            }
        return Completion(content=json.dumps(body))


def test_one_experience_entry_with_dates_description_and_technologies() -> None:
    with pymupdf.open() as pdf:
        page, y = pdf.new_page(), 50.0
        for text, size, bold in LINES:
            page.insert_text((50, y), text, fontsize=size, fontname="hebo" if bold else "helv")
            y += size + 6
        document = parse_pdf(pdf.tobytes())
    (entry,) = extract_with_llm(document, LlmGateway(Model(), "fake")).profile.experience
    assert (entry.title, entry.organization, entry.location) == (
        "Stagiaire en ingenierie IA, projet Orion",
        "Datalab",
        "Sfax",
    )
    assert entry.dates is not None
    assert (entry.dates.raw, entry.dates.start, entry.dates.end) == (
        "juin 2026 - sept. 2026",
        "2026-06",
        "2026-09",
    )
    assert entry.highlights == [
        "Amelioration de la generation de flux RPA pour tester des applications sur "
        "plusieurs appareils.",
        "Developpement d'un chatbot RAG a partir de la documentation du projet Orion.",
    ]
    assert entry.technologies == ["Python", "FastAPI", "LangChain", "Qdrant", "Ollama"]
    assert len(entry.evidence) == 7  # every source line stays traceable


def test_model_variance_is_absorbed_by_deterministic_checks() -> None:
    from app.extraction.entries import _complete, clean_technology

    assert clean_technology("Helm charts") == "Helm"
    assert clean_technology("Prometheus monitoring") == "Prometheus"
    assert clean_technology("AWS Lambda") == "AWS Lambda"
    assert clean_technology("40k articles") is None
    segments = ["Detection de fake news", "Universite de Carthage"]
    assert _complete("Universite de Carth", segments) == "Universite de Carthage"
    assert _complete("Universite de Carthage", segments) == "Universite de Carthage"
