"""Subject documents (docs/SUBJECT_DOCUMENTS.md): a synthetic company catalogue of PFE
subjects read into an outline and subjects, ranked against the CV, analysed once and kept.

Fictitious company and subjects only; no real document.
"""

from collections.abc import Iterator
from typing import Any

import pymupdf
import pytest
from fastapi.testclient import TestClient
from test_ats import EXTRACTION
from test_catalog import CountingModel
from test_search import cv

from app.core.config import Settings
from app.documents.layout import DocumentLayout, LayoutLine, PageLayout
from app.extraction.models import LlmExtraction
from app.llm.gateway import LlmGateway
from app.llm.routing import CascadeRouter
from app.main import create_app
from app.subjects.reader import is_label, read_subjects

Line = tuple[str, float, bool]  # text, font size, bold

INTRO: list[Line] = [
    ("Catalogue des sujets PFE 2027", 22, True),
    ("Societe Fictive Tech", 14, False),
    ("Nous concevons des logiciels pour des clients du secteur public et prive.", 10, False),
    ("Nos valeurs", 16, True),
    ("Qualite, partage et apprentissage continu au sein de nos equipes.", 10, False),
]
API: list[Line] = [
    ("Sujet 1 : Plateforme API de gestion des stages", 16, True),
    ("Description", 12, True),
    ("Developper une API REST pour suivre les stagiaires et leurs evaluations.", 10, False),
    ("Competences requises", 12, True),
    ("- Python", 10, False),
    ("- FastAPI", 10, False),
    ("- Docker", 10, False),
]
MOBILE: list[Line] = [
    ("Sujet 2 : Application mobile de covoiturage", 16, True),
    ("Missions", 12, True),
    ("Concevoir une application mobile pour organiser le covoiturage des employes.", 10, False),
    ("Competences requises", 12, True),
    ("- Kotlin", 10, False),
    ("- Firebase", 10, False),
]
ACCOUNTING: list[Line] = [
    ("Sujet 3 : Automatisation du rapprochement comptable", 16, True),
    ("Missions", 12, True),
    (
        "Automatiser le rapprochement bancaire mensuel du service financier de la societe.",
        10,
        False,
    ),
    ("Competences requises", 12, True),
    ("- Comptabilite generale", 10, False),
    ("- Excel", 10, False),
    ("Contact", 16, True),
    ("Envoyez votre candidature a rh@exemple.test avant mars.", 10, False),
]


def pdf(*pages: list[Line]) -> bytes:
    with pymupdf.open() as document:
        for lines in pages:
            page, y = document.new_page(), 60.0
            for text, size, bold in lines:
                page.insert_text((50, y), text, fontsize=size, fontname="hebo" if bold else "helv")
                y += size + 8
        return bytes(document.tobytes())


CATALOGUE = pdf(INTRO + API + MOBILE, ACCOUNTING)


@pytest.fixture
def setup() -> Iterator[tuple[TestClient, CountingModel, str]]:
    app = create_app(Settings(web_dir=None, database_url=None))
    model = CountingModel()
    app.state.llm = CascadeRouter([LlmGateway(model, "fake")])
    with TestClient(app) as client:
        cv_id = app.state.analyses.put(_extraction(), {})
        yield client, model, cv_id


def _extraction() -> LlmExtraction:
    return EXTRACTION.model_copy(update={"profile": cv()})


def upload(client: TestClient, cv_id: str, content: bytes = CATALOGUE) -> dict[str, Any]:
    answer = client.post(
        "/api/v1/subjects/documents",
        files={"file": ("catalogue-fictif.pdf", content, "application/pdf")},
        data={"cv_id": cv_id},
    )
    assert answer.status_code == 201, answer.text
    body: dict[str, Any] = answer.json()
    return body


# ---------------------------------------------------------------- reading the document


def test_labels_start_subjects_and_section_names_do_not() -> None:
    for text in ("Sujet 3 : Chatbot", "PFE n°12 - Vision", "Projet 2 – API", "AI-04 : RAG"):
        assert is_label(text), text
    for text in ("Missions", "Profil recherché", "Le projet", "Stagiaire motivé"):
        assert not is_label(text), text


def test_catalogue_gives_its_outline_and_one_subject_per_label(
    setup: tuple[TestClient, CountingModel, str],
) -> None:
    client, model, cv_id = setup
    document = upload(client, cv_id)
    assert document["kind"] == "catalogue" and document["pages"] == 2
    assert document["name"] == "catalogue-fictif"
    roles = {h["text"]: h["role"] for h in document["outline"]}
    assert roles["Catalogue des sujets PFE 2027"] == "titre"
    assert roles["Nos valeurs"] == "titre"
    assert roles["Sujet 2 : Application mobile de covoiturage"] == "sujet"
    assert roles["Missions"] == "rubrique"
    subjects = document["subjects"]
    assert [s["title"] for s in subjects] == [
        "Sujet 1 : Plateforme API de gestion des stages",
        "Sujet 2 : Application mobile de covoiturage",
        "Sujet 3 : Automatisation du rapprochement comptable",
    ]
    assert [s["page"] for s in subjects] == [1, 1, 2]
    assert "Nos valeurs" not in subjects[0]["text"]  # the company presentation is no subject
    assert "rh@exemple.test" not in subjects[2]["text"]  # 'Contact' ends the last subject
    assert {"Python", "FastAPI", "Docker"} <= set(subjects[0]["technologies"])
    assert subjects[0]["domains"]
    # quick ranking (0 token): the API subject names the CV's skills, accounting none
    assert subjects[0]["prefilter"] > 0 and subjects[2]["prefilter"] == 0
    assert all(s["analysis"] is None for s in subjects) and model.requests == 0


def _layout(lines: list[tuple[str, float, bool]]) -> DocumentLayout:
    items = [
        LayoutLine(id=f"p1-l{n}", page=1, block_id="b", text=text, start=0, end=len(text),
                   bbox=(50, 60 + 30 * n, 500, 70 + 30 * n), font_size=size, bold=bold)
        for n, (text, size, bold) in enumerate(lines, 1)
    ]  # fmt: skip
    return DocumentLayout(pages=[PageLayout(page=1, columns=1, body_font_size=10, lines=items)])


def test_without_labels_subjects_are_cut_at_the_title_size_that_reads_like_offers() -> None:
    unlabelled = [(text.split(" : ", 1)[-1], size, bold) for text, size, bold in API + MOBILE]
    reading = read_subjects(_layout(unlabelled))
    assert [title for title, _, _ in reading.subjects] == [
        "Plateforme API de gestion des stages",
        "Application mobile de covoiturage",
    ]
    assert "subjects_cut_by_title_size" in reading.warnings


def test_a_single_subject_pdf_is_one_subject_and_a_brochure_has_none() -> None:
    single = read_subjects(_layout(API))
    assert single.kind == "sujet" and len(single.subjects) == 1
    brochure = read_subjects(_layout(INTRO))
    assert brochure.kind == "autre" and brochure.subjects == []


# ---------------------------------------------------------------- analysed once, then kept


def test_a_subject_is_analysed_once_and_its_percentage_follows_the_cv(
    setup: tuple[TestClient, CountingModel, str],
) -> None:
    client, model, cv_id = setup
    document = upload(client, cv_id)
    path = f"/api/v1/subjects/documents/{document['id']}/subjects/0"
    first = client.post(f"{path}/analyse", json={"cv_id": cv_id})
    assert first.status_code == 200, first.text
    analysis = first.json()["analysis"]
    assert analysis["score"] is not None and analysis["mandatory"] == "3/3"
    calls = model.requests
    assert calls > 0
    again = client.post(f"{path}/analyse", json={"cv_id": cv_id}).json()
    assert again["analysis"] == analysis and model.requests == calls  # kept: no model call

    reopened = client.get(f"/api/v1/subjects/documents/{document['id']}", params={"cv_id": cv_id})
    assert reopened.json()["subjects"][0]["analysis"]["score"] == analysis["score"]
    assert "extraction" not in reopened.json()["subjects"][0]  # stays on the server
    listed = client.get("/api/v1/subjects/documents").json()
    assert listed[0]["analysed"] == 1 and listed[0]["best"] == analysis["score"]

    # « Analyse complète »: the kept extraction goes to « CV × Offre », no new extraction
    opened = client.post(f"{path}/offer")
    assert opened.status_code == 200, opened.text
    assert model.requests == calls
    assert set(opened.json()["mandatory_skills"]) >= {"Python", "FastAPI", "Docker"}
    match = client.post(
        "/api/v1/match", json={"cv_id": cv_id, "offer_id": opened.json()["offer_id"]}
    )
    assert match.status_code == 200, match.text


def test_documents_can_be_deleted_and_unknown_ones_are_404(
    setup: tuple[TestClient, CountingModel, str],
) -> None:
    client, _, cv_id = setup
    document = upload(client, cv_id)
    assert client.delete(f"/api/v1/subjects/documents/{document['id']}").status_code == 204
    assert client.get("/api/v1/subjects/documents").json() == []
    gone = client.post(
        f"/api/v1/subjects/documents/{document['id']}/subjects/0/analyse", json={"cv_id": cv_id}
    )
    assert gone.status_code == 404
    assert client.delete(f"/api/v1/subjects/documents/{document['id']}").status_code == 404


def test_a_pdf_without_subjects_is_kept_with_its_outline_only(
    setup: tuple[TestClient, CountingModel, str],
) -> None:
    client, _, cv_id = setup
    document = upload(client, cv_id, pdf(INTRO))
    assert document["kind"] == "autre" and document["subjects"] == []
    assert [h["text"] for h in document["outline"]][:1] == ["Catalogue des sujets PFE 2027"]


def test_an_applied_subject_joins_the_applications(
    setup: tuple[TestClient, CountingModel, str],
) -> None:
    client, _, cv_id = setup
    document = upload(client, cv_id)
    key = f"document://{document['id']}/0"
    application = {
        "key": key, "source": "document", "url": None, "title": "Sujet 1",
        "company": "catalogue-fictif", "applied": 0,
    }  # fmt: skip
    assert client.put("/api/v1/me/applications", json=application).status_code == 200
    assert [a["key"] for a in client.get("/api/v1/me/applications").json()] == [key]


def test_documents_belong_to_their_account() -> None:
    from test_auth import ALICE, BOB, settings, signup

    with TestClient(create_app(settings())) as client:
        signup(client, ALICE)
        me = client.get("/api/v1/auth/me").json()["user"]["id"]
        cv_id = client.app.state.analyses.put(_extraction(), {}, me)  # type: ignore[attr-defined]
        document = upload(client, cv_id)
        client.post("/api/v1/auth/logout")
        signup(client, BOB)  # another account sees nothing, not even that it exists
        assert client.get("/api/v1/subjects/documents").json() == []
        assert client.delete(f"/api/v1/subjects/documents/{document['id']}").status_code == 404


def test_a_dashboard_is_not_the_bi_tool() -> None:
    from app.subjects.ranking import known_terms

    assert "Tableau" not in known_terms("Développer un tableau de bord avec React")
    assert "Tableau" in known_terms("Visualisation avec Tableau et Power BI")
