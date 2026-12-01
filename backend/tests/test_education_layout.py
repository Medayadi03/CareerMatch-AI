"""Right-aligned dates, school on the line below the degree, skill labels (synthetic replica).

Observed on a real CV: dates and cities written as separate blocks at the right margin were
detected as a second column and read after the page (dates lost from education), the school
line became the description, and the skill-group label was returned as a skill.
"""

import json

import pymupdf

from app.documents.layout import inspect_layout
from app.documents.parser import parse_pdf
from app.extraction.entries import DATE_SPAN
from app.extraction.extractor import extract_with_llm
from app.llm.gateway import LlmGateway
from app.llm.types import Completion, CompletionRequest

NOW = "Sept. 2023 - present"
ROWS = [
    ("Nadia Synthetique", 18, True, None),
    ("Etudiante ingenieure", 10, False, None),
    ("FORMATION", 12, True, None),
    ("Cycle ingenieur en genie informatique industriel (3e annee)", 10, True, NOW),
    ("Ecole nationale d'electronique et des telecommunications (ENET-X)", 9, False, "Sfax"),
    ("Cycle preparatoire en mathematiques et physique", 10, True, "2021 - 2023"),
    ("Faculte des sciences de Sfax", 9, False, None),
    ("COMPETENCES", 12, True, None),
    ("Agents et IA generative : systemes multi-agents, LLM, LangGraph, RAG,", 9, False, None),
    ("ingenierie de prompts", 9, False, None),
]  # fmt: skip


def replica() -> bytes:
    with pymupdf.open() as pdf:
        page, y = pdf.new_page(), 50.0
        for text, size, bold, right in ROWS:
            page.insert_text((50, y), text, fontsize=size, fontname="hebo" if bold else "helv")
            if right:  # a separate text block pushed to the right margin
                width = pymupdf.get_text_length(right, fontname="helv", fontsize=9)
                page.insert_text((545 - width, y), right, fontsize=9, fontname="helv")
            y += size + 7
        return bytes(pdf.tobytes())


def entry(title: str) -> dict[str, object]:
    empty: dict[str, object] = {
        "organization": None,
        "location": None,
        "dates": None,
        "technologies": [],
    }
    return {"line": 1, "type": "new_item", "title": title, **empty}


class Model:
    """Worst case: the model gives titles only, and repeats the skill label as a skill."""

    name = "fake"

    def complete(self, request: CompletionRequest) -> Completion:
        task = request.messages[1].content.split("\n", 1)[0]
        body: dict[str, object]
        if task.startswith("TASK: identity"):
            body = dict.fromkeys(
                ("full_name", "headline", "location", "target_role", "presentation_start")
            )
            body["full_name"] = "Nadia Synthetique"
        elif task.startswith("TASK: skills"):
            names = ["Agents et IA generative", "systemes multi-agents", "LLM", "LangGraph"]
            names += ["RAG", "ingenierie de prompts"]
            items = [{"name": n, "assertion": "claimed"} for n in names]
            body = {"subheadings": [], "items": items}
        else:
            body = {
                "lines": [
                    entry("Cycle ingenieur en genie informatique industriel (3e annee)"),
                    entry("Cycle preparatoire en mathematiques et physique"),
                ]
            }
        return Completion(content=json.dumps(body))


def test_right_aligned_fields_are_not_a_second_column() -> None:
    (page,) = inspect_layout(parse_pdf(replica())).pages
    assert page.columns == 1
    texts = [line.text for line in page.lines]
    # Each date follows its own title (same visual row, left to right).
    assert texts[texts.index(ROWS[3][0]) + 1] == "Sept. 2023 - present"
    assert texts[texts.index(ROWS[5][0]) + 1] == "2021 - 2023"


def test_education_entry_gets_dates_school_and_place() -> None:
    profile = extract_with_llm(parse_pdf(replica()), LlmGateway(Model(), "fake")).profile
    first, second = profile.education
    assert first.organization == "Ecole nationale d'electronique et des telecommunications (ENET-X)"
    assert first.location == "Sfax"
    assert first.dates is not None and (first.dates.start, first.dates.is_current) == (
        "2023-09",
        True,
    )
    assert first.highlights == []  # the school is not a description line
    assert second.organization == "Faculte des sciences de Sfax"
    assert second.dates is not None and second.dates.raw == "2021 - 2023"
    assert second.highlights == []


def test_skill_label_is_a_category_not_a_skill() -> None:
    profile = extract_with_llm(parse_pdf(replica()), LlmGateway(Model(), "fake")).profile
    names = {skill.name: skill.category for skill in profile.skills}
    assert "Agents et IA generative" not in names
    # The wrapped line keeps the category of the line it continues.
    assert names["ingenierie de prompts"] == "Agents et IA generative"
    assert names["LLM"] == "Agents et IA generative"


def test_typographic_apostrophe_in_ongoing_dates() -> None:
    match = DATE_SPAN.search("Sept. 2023 – aujourd’hui")
    assert match is not None and match.group() == "Sept. 2023 – aujourd’hui"
