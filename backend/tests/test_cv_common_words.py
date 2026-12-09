"""CV side of the common-word rule: 'tableau de bord' is a dashboard, not the BI tool."""

import json

import pymupdf

from app.documents.parser import parse_pdf
from app.extraction.extractor import extract_with_llm
from app.llm.gateway import LlmGateway
from app.llm.types import Completion, CompletionRequest

LINES = [
    ("Sami Synthetique", 18, True),
    ("Etudiant en informatique", 10, False),
    ("PROJETS", 12, True),
    ("Suivi des ventes | Projet academique", 10, True),
    ("• Creation d'un tableau de bord de suivi des ventes avec Power BI", 9, False),
    ("• Visualisation complementaire sous Tableau", 9, False),
    ("COMPETENCES", 12, True),
    ("Outils : Excel, tableau de bord, Docker", 9, False),
]


def label(line: int, kind: str, **fields: object) -> dict[str, object]:
    empty = {"title": None, "organization": None, "location": None, "dates": None}
    return {"line": line, "type": kind, **empty, "technologies": [], **fields}


class Model:
    """Returns the mistakes to catch: 'Tableau' read from 'tableau de bord'."""

    name = "fake"

    def __init__(self, second_bullet: bool) -> None:
        self.second_bullet = second_bullet

    def complete(self, request: CompletionRequest) -> Completion:
        task = request.messages[1].content.split("\n", 1)[0]
        body: dict[str, object]
        if task.startswith("TASK: identity"):
            body = {
                "full_name": "Sami Synthetique", "headline": None, "location": None,
                "target_role": None, "presentation_start": None,
            }  # fmt: skip
        elif task.startswith("TASK: skills"):
            body = {
                "subheadings": [],
                "items": [{"name": n} for n in ("Excel", "Tableau", "Docker")],
            }
        else:
            details = [label(2, "detail", technologies=["Tableau", "Power BI"])]
            if self.second_bullet:
                details.append(label(3, "detail", technologies=["Tableau"]))
            body = {"lines": [label(1, "new_item", title="Suivi des ventes"), *details]}
        return Completion(content=json.dumps(body))


def cv(second_bullet: bool) -> tuple[list[str], list[str], list[str]]:
    lines = LINES if second_bullet else [line for line in LINES if "Visualisation" not in line[0]]
    with pymupdf.open() as pdf:
        page, y = pdf.new_page(), 50.0
        for text, size, bold in lines:
            page.insert_text((50, y), text, fontsize=size, fontname="hebo" if bold else "helv")
            y += size + 6
        document = parse_pdf(pdf.tobytes())
    extraction = extract_with_llm(document, LlmGateway(Model(second_bullet), "fake"))
    (project,) = extraction.profile.projects
    reasons: list[str] = [r.reason for trace in extraction.sections for r in trace.rejections]
    return project.technologies, [s.name for s in extraction.profile.skills], reasons


def test_dashboard_is_not_the_tool_tableau_in_a_cv() -> None:
    technologies, skills, reasons = cv(second_bullet=False)
    assert "Power BI" in technologies and "Tableau" not in technologies
    assert "Tableau" not in skills and {"Excel", "Docker"} <= set(skills)
    assert reasons.count("common_word") == 2  # project technology + skill


def test_tableau_written_as_the_tool_is_kept() -> None:
    technologies, _, _ = cv(second_bullet=True)
    assert "Tableau" in technologies  # 'sous Tableau': capital, outside the fixed phrase


def test_ats_does_not_find_tableau_in_a_dashboard() -> None:
    from app.ats.keywords import cv_items, keyword_results
    from app.extraction.models import CandidateProfile, Entry
    from app.offers.models import Requirement

    def profile(highlight: str) -> CandidateProfile:
        entry = Entry(kind="projects", title="Projet", highlights=[highlight], evidence=["p1-l5"])
        return CandidateProfile(document_sha256="0" * 64, projects=[entry])

    tableau = Requirement(
        name="Tableau", category="technical", strength="mandatory", reason="test",
        source="- Tableau", evidence=["o-l1"],
    )  # fmt: skip
    (dashboard,) = keyword_results([tableau], cv_items(profile("Création d'un tableau de bord RH")))
    assert dashboard.status == "non_trouve"
    (tool,) = keyword_results([tableau], cv_items(profile("Reporting with Tableau and SQL")))
    assert tool.status == "trouve_litteral"
