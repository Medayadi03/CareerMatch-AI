# ruff: noqa: E501  (synthetic PDF layouts are kept one line per page row)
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
    assert [found.title for found in reading.subjects] == [
        "Plateforme API de gestion des stages",
        "Application mobile de covoiturage",
    ]
    # Both subjects open on a missions-like section: the template rule finds the same cut.
    assert reading.method in ("title_size", "repeated_sections")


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


# ---------------------------------------------------------------- scanned catalogues (OCR)


def _tsv(rows: list[tuple[int, int, int, int, int, int, str]]) -> str:
    """Tesseract TSV words: (block, par, line, left, top, height, word); 60 px wide each."""
    head = "\t".join(
        "level page_num block_num par_num line_num word_num left top width height conf text".split()
    )
    body = [
        f"5\t1\t{b}\t{p}\t{ln}\t1\t{left}\t{top}\t60\t{h}\t91.5\t{word}"
        for b, p, ln, left, top, h, word in rows
    ]
    return "\n".join([head, *body])


def test_ocr_lines_keep_their_box_and_size_in_pdf_points() -> None:
    from app.documents.pdf_ocr import tsv_lines

    zoom = 200 / 72
    tsv = _tsv([(1, 1, 1, 100, 100, 44, "Sujet"), (1, 1, 1, 170, 102, 40, "1"),
                (1, 1, 2, 100, 200, 28, "Python")])  # fmt: skip
    title, body = tsv_lines(tsv, page=3, scale=zoom)
    assert (title.page, title.text, body.text) == (3, "Sujet 1", "Python")
    assert title.font_size == round(44 / zoom, 1) and title.font_size > body.font_size
    assert title.bbox[0] == round(100 / zoom, 1)


def _scan(page: int, lines: list[Line]) -> Any:
    from app.documents.pdf_ocr import OcrLine, PdfOcrOutput

    items = [
        OcrLine(page=page, text=text, bbox=(50, 60 + 30 * n, 400, 60 + 30 * n + size),
                font_size=size + 0.3 * (n % 2), confidence=88.0)
        for n, (text, size, _bold) in enumerate(lines)
    ]  # fmt: skip
    return PdfOcrOutput(
        lines=items, pages=[page], failed=[], mean_confidence=88.0,
        low_confidence_lines=0, wall_ms=1200.0,
    )  # fmt: skip


def test_a_scanned_page_is_read_by_ocr_and_cut_into_subjects(
    setup: tuple[TestClient, CountingModel, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    client, _, cv_id = setup
    misread = [(t.replace("- Python", "- Pyth0n"), s, b) for t, s, b in API]
    scanned = _scan(2, misread + MOBILE)
    calls: list[list[int]] = []

    def fake_ocr(content: bytes, pages: list[int], languages: str) -> Any:
        calls.append(pages)
        return scanned

    monkeypatch.setattr("app.api.subjects.ocr_pdf_isolated", fake_ocr)
    with pymupdf.open() as document:  # page 1 has text, page 2 is an image only (a scan)
        page = document.new_page()
        page.insert_text((50, 60), "Catalogue des sujets PFE 2027", fontsize=22, fontname="hebo")
        document.new_page().draw_rect(pymupdf.Rect(50, 50, 300, 300), fill=(0.8, 0.8, 0.8))
        content = bytes(document.tobytes())
    answer = upload(client, cv_id, content)
    assert calls == [[2]]  # only the page without text goes to OCR
    assert answer["ocr"]["pages"] == [2] and answer["ocr"]["mean_confidence"] == 88.0
    assert "Pyth0n -> Python" in answer["ocr"]["corrections"]
    titles = [s["title"] for s in answer["subjects"]]
    assert titles == [
        "Sujet 1 : Plateforme API de gestion des stages",
        "Sujet 2 : Application mobile de covoiturage",
    ]
    assert all(s["page"] == 2 for s in answer["subjects"])
    assert "Python" in answer["subjects"][0]["technologies"]


def test_title_sizes_a_few_tenths_apart_are_one_level() -> None:
    from app.subjects.reader import _levels

    assert _levels([16.0, 15.6, 16.3, 12.0, 22.0]) == {22.0: 1, 16.3: 2, 16.0: 2, 15.6: 2, 12.0: 3}


def test_catalogues_go_up_to_120_pages_and_a_larger_file_on_this_route_only() -> None:
    settings = Settings(web_dir=None, database_url=None, pdf_max_bytes=100_000)
    assert settings.subject_pdf_max_pages == 120
    app = create_app(settings)
    with TestClient(app) as client:
        cv_id = app.state.analyses.put(_extraction(), {})
        junk = b"%PDF-1.7\n" + b"0" * 300_000  # above the CV/offer limit, below the subject one
        files = {"file": ("big.pdf", junk, "application/pdf")}
        assert client.post("/api/v1/cv/extract", files=files).status_code == 413
        big = client.post("/api/v1/subjects/documents", files=files, data={"cv_id": cv_id})
        assert big.status_code == 422, big.text  # read, then refused as an invalid PDF
        too_long = upload_status(client, cv_id, pdf(*([[("Page", 10.0, False)]] * 121)))
        assert too_long == 413
        assert upload_status(client, cv_id, pdf(*([API] * 120))) == 201


def upload_status(client: TestClient, cv_id: str, content: bytes) -> int:
    files = {"file": ("catalogue.pdf", content, "application/pdf")}
    return client.post("/api/v1/subjects/documents", files=files, data={"cv_id": cv_id}).status_code


# ---------------------------------------------------------------- page-aware reading


def _pages(*pages: list[Line]) -> DocumentLayout:
    """One synthetic page per list; lines stacked from the top."""
    built = []
    for number, lines in enumerate(pages, 1):
        items = [
            LayoutLine(id=f"p{number}-l{n}", page=number, block_id="b", text=text, start=0,
                       end=len(text), bbox=(50, 60 + 30 * n, 500, 60 + 30 * n + size),
                       font_size=size, bold=bold)
            for n, (text, size, bold) in enumerate(lines, 1)
        ]  # fmt: skip
        built.append(PageLayout(page=number, columns=1, body_font_size=10, lines=items))
    return DocumentLayout(pages=built)


def _sheet(title: str, task: str, tools: str, size: float = 16) -> list[Line]:
    return [
        (title, size, True),
        ("Contexte", 12, True),
        (f"Le service souhaite {task} pour ses equipes internes.", 10, False),
        ("Missions", 12, True),
        (f"Concevoir puis realiser la solution pour {task}.", 10, False),
        ("Competences requises", 12, True),
        *[(f"- {tool}", 10, False) for tool in tools.split(", ")],
    ]


FRAUD = _sheet("Detection de fraude bancaire", "detecter les fraudes", "Python, PyTorch, SQL")
CHATBOT = _sheet("Assistant conversationnel RAG", "repondre aux questions", "Python, LangChain")
SHOP = _sheet("Boutique en ligne", "vendre en ligne", "React, Node.js, PostgreSQL")


def test_one_subject_per_page_even_with_sub_titles_of_the_same_size() -> None:
    def split(sheet: list[Line]) -> list[Line]:  # a same-size sub-title in the middle
        return sheet[:5] + [("Environnement et outils", 16, True)] + sheet[5:]

    chatbot = [line for line in CHATBOT if line[0] != "Contexte"]  # not the same template
    reading = read_subjects(_pages(INTRO, split(FRAUD), split(chatbot), split(SHOP)))
    # The same sheet on every page: read as a template (ADR-058), sub-titles are rubrics.
    assert reading.method == "template"
    assert [(f.title, f.page) for f in reading.subjects] == [
        ("Detection de fraude bancaire", 2),
        ("Assistant conversationnel RAG", 3),
        ("Boutique en ligne", 4),
    ]
    assert "PyTorch" in reading.subjects[0].text  # the sub-title did not cut the subject


def test_a_title_page_then_its_presentation_on_the_next_page_is_one_subject() -> None:
    reading = read_subjects(_pages(FRAUD[:1], FRAUD[1:], CHATBOT[:1], CHATBOT[1:]))
    assert [(f.title, f.page, f.last_page) for f in reading.subjects] == [
        ("Detection de fraude bancaire", 1, 2),
        ("Assistant conversationnel RAG", 3, 4),
    ]
    # The presentation as written, up to 'Missions': copied, not reworded.
    assert reading.subjects[0].summary == (
        "Le service souhaite detecter les fraudes pour ses equipes internes."
    )
    assert all(f.section is None for f in reading.subjects)  # a title page is not a domain


def test_domain_pages_group_the_subjects_that_follow() -> None:
    reading = read_subjects(
        _pages(
            [("Intelligence artificielle", 24, True)],
            FRAUD,
            CHATBOT,
            [("Developpement web", 24, True), ("Applications pour nos clients.", 10, False)],
            SHOP,
        )
    )
    assert [(f.title, f.section) for f in reading.subjects] == [
        ("Detection de fraude bancaire", "Intelligence artificielle"),
        ("Assistant conversationnel RAG", "Intelligence artificielle"),
        ("Boutique en ligne", "Developpement web"),
    ]
    roles = {h.text: h.role for h in reading.outline}
    assert roles["Intelligence artificielle"] == roles["Developpement web"] == "domaine"
    assert roles["Boutique en ligne"] == "sujet" and roles["Missions"] == "rubrique"
    web = next(h for h in reading.outline if h.text == "Developpement web")
    assert web.excerpt == "Applications pour nos clients."  # copied, not reworded


def test_a_domain_field_under_the_title_is_the_subject_s_domain() -> None:
    labelled = [
        [("Sujet 1 : Detection de fraude bancaire", 16, True),
         ("Domaine : Intelligence artificielle", 10, False), *FRAUD[1:]],
        [("Sujet 2 : Boutique en ligne", 16, True), ("Domaine : Web", 10, False), *SHOP[1:]],
    ]  # fmt: skip
    reading = read_subjects(_pages(*labelled))
    assert [(f.title, f.section) for f in reading.subjects] == [
        ("Sujet 1 : Detection de fraude bancaire", "Intelligence artificielle"),
        ("Sujet 2 : Boutique en ligne", "Web"),
    ]
    assert "PyTorch" in reading.subjects[0].text


def test_running_headers_and_page_numbers_do_not_cut_or_pollute_a_subject() -> None:
    header = ("SOCIETE FICTIVE TECH - CATALOGUE PFE", 9, True)
    first = [("Sujet 1 : Detection de fraude bancaire", 16, True), *FRAUD[1:5]]
    rest = FRAUD[5:]
    second = [("Sujet 2 : Boutique en ligne", 16, True), *SHOP[1:]]
    pages = [
        [header, *body, (f"Page {n} / 4", 9, False)]
        for n, body in enumerate([INTRO, first, rest, second], 1)
    ]
    reading = read_subjects(_pages(*pages))
    fraud = reading.subjects[0]
    assert (fraud.page, fraud.last_page) == (2, 3) and "SQL" in fraud.text
    assert "SOCIETE FICTIVE" not in fraud.text and "Page" not in fraud.text
    assert all("SOCIETE FICTIVE" not in h.text for h in reading.outline)


def test_a_subject_sheet_template_without_visible_titles() -> None:
    def sheet(title: str, task: str, tools: str) -> list[Line]:
        about = f"Description : {task} pour les equipes internes de la societe."
        return [(title, 10, False), (about, 10, False),
                (f"Competences : {tools}", 10, False), ("Duree : 6 mois", 10, False)]  # fmt: skip

    sheets = [
        ("Detection d'anomalies sur des capteurs", "Concevoir un modele", "Python, PyTorch"),
        ("Tableau de bord RH", "Construire un tableau de bord des effectifs", "Power BI, SQL"),
        ("API de reservation de salles", "Developper une API REST", "FastAPI, Docker"),
    ]
    reading = read_subjects(_pages([line for args in sheets for line in sheet(*args)]))
    assert reading.method == "repeated_sections"
    assert [f.title for f in reading.subjects] == [
        "Detection d'anomalies sur des capteurs",
        "Tableau de bord RH",
        "API de reservation de salles",
    ]
    assert reading.subjects[1].summary == (
        "Description : Construire un tableau de bord des effectifs pour les equipes internes"
        " de la societe."
    )  # up to 'Competences :'
    top = reading.outline[0] if reading.outline else None
    assert top is None or "Detection" not in top.excerpt


def test_the_structure_agent_is_asked_only_when_rules_hesitate_and_is_checked() -> None:
    plain: list[Line] = [
        ("Detection de fraude bancaire", 10, False),
        (
            "Le service veut detecter les fraudes sur les virements avec Python et PyTorch.",
            10,
            False,
        ),
        ("Ce stage PFE dure six mois.", 10, False),
        ("Missions", 12, True),
        ("Entrainer et evaluer un modele de classification.", 10, False),
        ("Boutique en ligne", 10, False),
        ("En stage PFE, realiser une boutique en ligne avec React et Node.js.", 10, False),
        ("Profil recherche", 12, True),
        ("Bonne pratique de JavaScript et de SQL.", 10, False),
    ]
    asked: list[list[Any]] = []

    def agent(pool: list[Any]) -> tuple[set[int], set[int]]:
        asked.append(pool)
        missions = next(c.id for c in pool if c.text == "Missions")
        return {0, 5, missions, 999}, set()  # a section and an unknown id are refused

    rules = read_subjects(_layout(plain))
    assert rules.method == "whole_document" and len(rules.subjects) == 1
    helped = read_subjects(_layout(plain), agent=agent)
    assert helped.method == "local_model" and "subjects_cut_by_local_model" in helped.warnings
    assert [f.title for f in helped.subjects] == [
        "Detection de fraude bancaire",
        "Boutique en ligne",
    ]
    assert {c.text for c in asked[0]} >= {"Detection de fraude bancaire", "Boutique en ligne"}
    assert read_subjects(_layout(plain), agent=lambda pool: None).method == "whole_document"
    asked.clear()
    read_subjects(_pages(INTRO, FRAUD, CHATBOT), agent=agent)
    assert asked == []  # the rules were sure: no model call


def test_the_structure_agent_sends_a_skeleton_and_keeps_only_listed_ids() -> None:
    from app.llm.types import Completion, CompletionRequest
    from app.subjects.reader import Candidate
    from app.subjects.structure_agent import StructureAgent

    seen: list[CompletionRequest] = []

    class Answer:
        name = "fake"

        def complete(self, request: CompletionRequest) -> Completion:
            seen.append(request)
            return Completion(content='{"subjects": [3, 7, 42], "domains": [1]}')

    pool = [Candidate(id=i, page=1, text=f"Ligne {i}", size=1.0, bold=False, role=None,
                      own=5, after="suite") for i in (1, 3, 7)]  # fmt: skip
    agent = StructureAgent(CascadeRouter([LlmGateway(Answer(), "fake")]))
    assert agent(pool) == ({3, 7}, {1})
    assert "3 | p1 | 1.00 | - | - | 5 chars | Ligne 3 >> suite" in seen[0].messages[1].content


def test_a_header_picked_by_the_agent_gives_way_to_the_subject_title_below_it() -> None:
    lines: list[Line] = [
        ("Propositions de stage", 12, False),
        ("Analyse de sentiments des avis clients", 10, False),
        (
            "Le stagiaire classera les avis clients avec des modeles NLP en Python et PyTorch.",
            10,
            False,
        ),  # noqa: E501
        ("Il presentera les resultats dans un rapport de stage PFE.", 10, False),
        ("Migration vers Kubernetes", 10, False),
        (
            "Le stage PFE consiste a conteneuriser les services avec Docker et Kubernetes.",
            10,
            False,
        ),
        ("Une connaissance de Linux et de Git est attendue pour ce stage.", 10, False),
    ]
    reading = read_subjects(_layout(lines), agent=lambda pool: ({0, 4}, set()))
    assert [f.title for f in reading.subjects] == [
        "Analyse de sentiments des avis clients",
        "Migration vers Kubernetes",
    ]


def test_a_short_domain_title_above_a_subject_title_is_not_one_wrapped_title() -> None:
    rows: list[Line] = [
        ("Societe Fictive Data", 12, True),
        ("Entreprise fictive specialisee dans la donnee et le cloud.", 10, False),
        ("Data et IA", 12, True),
        ("Prevision des ventes en magasin", 12, True),
        ("Construire un modele de prevision des ventes avec Python et scikit-learn.", 10, False),
        ("Classification de documents", 12, True),
        ("Classer les courriers entrants avec du NLP et des transformers.", 10, False),
        ("Cloud", 12, True),
        ("Supervision des serveurs", 12, True),
        ("Superviser les serveurs Linux et Docker avec Prometheus et Grafana.", 10, False),
    ]
    items = [  # widths follow the text, as in a real PDF
        LayoutLine(id=f"l{n}", page=1, block_id="b", text=text, start=0, end=len(text),
                   bbox=(50, 60 + 30 * n, 50 + 5.5 * len(text), 60 + 30 * n + size),
                   font_size=size, bold=bold)
        for n, (text, size, bold) in enumerate(rows)
    ]  # fmt: skip
    layout = DocumentLayout(pages=[PageLayout(page=1, columns=1, body_font_size=10, lines=items)])

    def agent(pool: list[Any]) -> tuple[set[int], set[int]]:
        ids = {c.text: c.id for c in pool}
        titles = ("Prevision des ventes en magasin", "Classification de documents")
        return {ids[t] for t in (*titles, "Supervision des serveurs")}, set()

    reading = read_subjects(layout, agent=agent)
    assert [(f.title, f.section) for f in reading.subjects] == [
        ("Prevision des ventes en magasin", "Data et IA"),
        ("Classification de documents", "Data et IA"),  # 'Cloud' below it is not its field
        ("Supervision des serveurs", "Cloud"),
    ]


# ---------------------------------------------------------------- one subject, shown once


def test_a_subject_cited_on_an_overview_page_is_shown_once_with_its_full_page() -> None:
    overview: list[Line] = [
        ("Sujets proposes", 18, True),
        ("Sujet 1 : Detection de fraude bancaire", 12, True),
        ("Detecter les fraudes sur les virements avec Python et PyTorch en stage PFE.", 10, False),
        ("Sujet 2 : Boutique en ligne", 12, True),
        (
            "Realiser une boutique en ligne avec React et Node.js pour nos clients en stage.",
            10,
            False,
        ),  # noqa: E501
    ]
    reading = read_subjects(
        _pages(
            overview,
            [("Sujet 1 : Detection de fraude bancaire", 16, True), *FRAUD[1:]],
            [("Sujet 2 : Boutique en ligne", 16, True), *SHOP[1:]],
        )
    )
    assert [(f.title, f.page, f.mentions) for f in reading.subjects] == [
        ("Sujet 1 : Detection de fraude bancaire", 2, [1]),
        ("Sujet 2 : Boutique en ligne", 3, [1]),
    ]
    assert all("Missions" in f.text for f in reading.subjects)  # the full presentation
    assert "subject_mentioned_more_than_once" in reading.warnings
    starts = [h for h in reading.outline if h.role == "sujet"]
    assert [h.page for h in starts] == [2, 3]  # the mentions stay in the structure as titles


def test_a_title_repeated_on_the_next_page_continues_the_same_subject() -> None:
    first: list[Line] = [
        ("Detection de fraude bancaire", 16, True),
        ("Contexte", 12, True),
        (
            "Le service veut detecter les fraudes sur les virements avec Python et PyTorch.",
            10,
            False,
        ),
        ("Missions", 12, True),
        (
            "Entrainer un modele de classification puis mesurer sa precision sur un jeu de test.",
            10,
            False,
        ),  # noqa: E501
    ]
    second: list[Line] = [
        ("Detection de fraude bancaire (suite)", 16, True),
        ("Competences requises", 12, True),
        ("- Python", 10, False),
        ("- SQL", 10, False),
        ("Livrables", 12, True),
        (
            "Un rapport de stage et un prototype deploye avec Docker sur le serveur interne.",
            10,
            False,
        ),
    ]
    reading = read_subjects(_pages(first, second, CHATBOT))
    assert [(f.title, f.page, f.last_page) for f in reading.subjects] == [
        ("Detection de fraude bancaire", 1, 2),
        ("Assistant conversationnel RAG", 3, 3),
    ]
    assert "Livrables" in reading.subjects[0].text and "(suite)" not in reading.subjects[0].text


def test_two_different_subjects_with_the_same_title_stay_two() -> None:
    web = _sheet("Stage developpeur web", "refondre le site marketing", "React, TypeScript, CSS")
    other = _sheet("Stage developpeur web", "automatiser la paie", "Java, Spring, PostgreSQL")
    reading = read_subjects(_pages(web, other))
    assert [(f.title, f.page) for f in reading.subjects] == [
        ("Stage developpeur web", 1),
        ("Stage developpeur web", 2),
    ]
    assert "same_title_different_subjects" in reading.warnings


def test_the_same_presentation_printed_twice_is_one_subject() -> None:
    reading = read_subjects(_pages(FRAUD, CHATBOT, FRAUD))  # e.g. listed under two domains
    assert [(f.title, f.page, f.mentions) for f in reading.subjects] == [
        ("Detection de fraude bancaire", 1, [3]),
        ("Assistant conversationnel RAG", 2, []),
    ]


def test_an_overview_page_and_a_half_subject_continued_on_the_next_page() -> None:
    overview: list[Line] = [
        ("Catalogue PFE 2027", 22, True),
        ("Detection de fraude bancaire", 11, True),
        ("Un modele pour reperer les virements suspects.", 10, False),
        ("Assistant conversationnel RAG", 11, True),
        ("Un chatbot pour les questions internes.", 10, False),
    ]
    half = CHATBOT[:5]  # Contexte and Missions only: not a subject on its own
    rest = [("Assistant conversationnel RAG (suite)", 16, True), *CHATBOT[5:]]
    reading = read_subjects(_pages(overview, FRAUD, half, rest))
    assert [(f.title, f.page, f.last_page, f.mentions) for f in reading.subjects] == [
        ("Detection de fraude bancaire", 2, 2, [1]),
        ("Assistant conversationnel RAG", 3, 4, [1]),
    ]
    assert "LangChain" in reading.subjects[1].text


PLAIN_CONTENTS: list[list[Line]] = [
    [("Liste des sujets", 10, False), ("Analyse de sentiments des avis clients", 10, False),
     ("Migration de l'infrastructure vers Kubernetes", 10, False),
     ("Application de suivi de flotte", 10, False)],
    [("Analyse de sentiments des avis clients", 10, False),
     ("Le service client recoit des milliers d'avis a classer avec du NLP en Python.", 10, False),
     ("Migration de l'infrastructure vers Kubernetes", 10, False),
     ("Le stage PFE consiste a conteneuriser les services avec Docker et Kubernetes.", 10, False),
     ("Application de suivi de flotte", 10, False),
     ("Le stagiaire developpera une application web React et une API Node.js.", 10, False)],
]  # fmt: skip


def test_the_document_s_own_contents_list_cuts_the_subjects() -> None:
    reading = read_subjects(_pages(*PLAIN_CONTENTS))
    assert reading.method == "contents"
    assert [(f.title, f.page, f.mentions) for f in reading.subjects] == [
        ("Analyse de sentiments des avis clients", 2, [1]),
        ("Migration de l'infrastructure vers Kubernetes", 2, [1]),
        ("Application de suivi de flotte", 2, [1]),
    ]


def test_contents_lines_pointed_at_by_the_agent_move_to_the_presentations() -> None:
    from app.subjects.reader import _settle, candidates, outline

    pool = candidates(outline(_pages(*PLAIN_CONTENTS)))
    ids = {(c.page, c.text): c.id for c in pool}
    listed = {
        ids[(1, "Analyse de sentiments des avis clients")],
        ids[(1, "Application de suivi de flotte")],
    }  # noqa: E501
    assert _settle(listed, pool) == sorted(
        {
            ids[(2, "Analyse de sentiments des avis clients")],
            ids[(2, "Application de suivi de flotte")],
        }  # noqa: E501
    )


# ---------------------------------------------------------------- same result, less time


def test_the_same_pdf_again_gives_back_its_reading_and_kept_analyses(
    setup: tuple[TestClient, CountingModel, str],
) -> None:
    client, model, cv_id = setup
    first = upload(client, cv_id)
    path = f"/api/v1/subjects/documents/{first['id']}/subjects/0"
    analysis = client.post(f"{path}/analyse", json={"cv_id": cv_id}).json()["analysis"]
    calls = model.requests
    again = upload(client, cv_id)
    assert again["reused"] and again["id"] == first["id"] and not first["reused"]
    assert again["subjects"][0]["analysis"]["score"] == analysis["score"]
    assert model.requests == calls  # no reading, no model call
    assert len(client.get("/api/v1/subjects/documents").json()) == 1


def test_an_extraction_from_an_older_version_is_made_again_once(
    setup: tuple[TestClient, CountingModel, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.offers import extractor
    from app.subjects import service

    client, _, cv_id = setup
    document = upload(client, cv_id)
    path = f"/api/v1/subjects/documents/{document['id']}/subjects/0"
    client.post(f"{path}/analyse", json={"cv_id": cv_id})
    for module in (service, extractor):  # a new release of the extraction
        monkeypatch.setattr(module, "extraction_version", lambda *_: "a-newer-version")
    listed = client.get("/api/v1/subjects/documents").json()
    assert listed[0]["analysed"] == 0  # stale: shown as not analysed, never as current
    redone = client.post(f"{path}/analyse", json={"cv_id": cv_id})
    assert redone.status_code == 200 and redone.json()["analysis"] is not None
    # made again once (model answers from its cache: fast), then kept as current
    assert client.get("/api/v1/subjects/documents").json()[0]["analysed"] == 1


# ---- Repeated sheet templates (ADR-058): layouts seen in real catalogues, fictional text.

FOOTER = ("Ce document appartient a Societe Fictive", 8, False)


def _ref_sheet(family: str, code: str, title: list[str], tools: str) -> list[Line]:
    """Everything bold at small sizes, the title cut by the big subject number."""
    return [
        (family, 10, True), (f"PFE-2027-{code}", 10, True), (title[0], 20, True),
        (code, 44, False), *[(t, 20, True) for t in title[1:]],
        ("DESCRIPTION", 11, True), ("Le projet vise a outiller une equipe interne de l'usine.", 15, False),
        ("COMPETENCES REQUISES", 11, True), (f"- Bonnes connaissances en {tools}", 15, False),
        ("CONDITIONS GENERALES", 11, True), ("Lieu : En entreprise", 12, True),
        ("Duree : 6 mois", 12, True), ("PROFIL", 11, True), ("Stagiaires : 1", 12, True),
        (tools, 10, True), ("Contact : stages@societe-fictive.example", 15, True),
        (f"Reference : PFE-2027-{code}", 15, True), FOOTER,
    ]  # fmt: skip


def test_a_repeated_sheet_template_gives_one_subject_per_sheet_with_its_family() -> None:
    reading = read_subjects(
        _pages(
            [("PFE BOOK 2027", 30, True), FOOTER],
            [("QUI SOMMES-NOUS ?", 20, True), ("Une entreprise fictive.", 10, False), FOOTER],
            _ref_sheet("IA & DATA", "01", ["Analyse de plans par IA pour", "la generation de nomenclatures"], "Python IA"),
            _ref_sheet("IA & DATA", "02", ["Plateforme de gestion des stagiaires"], "React Python"),
            _ref_sheet("CYBERSECURITE", "03", ["Supervision des incidents avec", "Zabbix"], "Zabbix Linux"),
        )
    )  # fmt: skip
    assert reading.method == "template"
    assert [(f.title, f.section, f.page) for f in reading.subjects] == [
        ("Analyse de plans par IA pour la generation de nomenclatures", "IA & DATA", 3),
        ("Plateforme de gestion des stagiaires", "IA & DATA", 4),
        ("Supervision des incidents avec Zabbix", "CYBERSECURITE", 5),
    ]
    assert "Bonnes connaissances en Zabbix Linux" in reading.subjects[2].text
    assert all("appartient" not in f.text for f in reading.subjects)  # page furniture
    roles = {h.text: h.role for h in reading.outline}
    assert roles["IA & DATA"] == "domaine" and roles["DESCRIPTION"] == "rubrique"


def _card(ref: str, project: str, title: list[str], family: str, chips: list[str]) -> list[Line]:
    """A subject card: a label, a letter-spaced project line, chips under 'Stack & mots-clés'."""
    return [
        ("  ".join(" ".join(word) for word in project.split()), 8, False),
        (f"Sujet {ref}", 11, True),
        *[(t, 24, True) for t in title], (family, 8, False),
        ("PROFIL", 7, False), ("Ingenieur / Master", 11, True), ("DUREE", 7, False),
        ("4 a 6 mois", 11, True), ("Competences necessaires", 11, True),
        ("Concevoir une API et une interface web, tests unitaires.", 9.8, False),
        ("Stack & mots-cles", 11, True), *[(c, 8.6, False) for c in chips],
        (f"Ce sujet est fait pour toi ? Postule avec la reference {ref}", 9, True),
        ("contact.fictif@example.org", 8.5, False),
    ]  # fmt: skip


def test_rubrics_repeated_on_every_card_are_never_subjects_and_titles_stay_whole() -> None:
    contents: list[Line] = [("SOMMAIRE", 20, True), ("Full stack : socle backend et frontend", 10, False),
                ("Chatbot RAG et evaluation", 10, False)]  # fmt: skip
    reading = read_subjects(
        _pages(
            contents,
            [("Projet 1", 30.0, True), ("Une plateforme fictive pour une ecole.", 11, False)],
            _card("1.1", "PROJET 1 · ECOLE", ["Full stack : socle backend et", "frontend"], "FULL STACK", ["frontend", "React"]),
            _card("1.2", "PROJET 1 · ECOLE", ["Chatbot RAG et evaluation"], "IA GENERATIVE", ["RAG", "frontend"]),
            _card("2.1", "PROJET 2 · SANTE", ["Detection d'anomalies"], "MACHINE LEARNING", ["Python", "frontend"]),
        )
    )  # fmt: skip
    titles = [f.title for f in reading.subjects]
    assert titles == [
        "Full stack : socle backend et frontend",
        "Chatbot RAG et evaluation",
        "Detection d'anomalies",
    ]
    assert reading.subjects[0].section == "PROJET 1 · ECOLE · FULL STACK"  # letter spacing removed
    assert all(f.mentions == [] for f in reading.subjects)  # no rubric merged across cards


def test_one_subject_written_as_numbered_rubrics_is_one_subject() -> None:
    reading = read_subjects(
        _pages(
            [("Assistant de recrutement fictif", 22, True),
             ("1. Domaine du projet", 14, True), ("Intelligence artificielle appliquee.", 9, False),
             ("2. Contexte et description", 14, True), ("Les equipes trient des CV.", 9, False),
             ("3. Objectifs et fonctionnalites", 14, True), ("Classer les candidatures.", 9, False)],
            [("Fonctionnalite", 12, True), ("Tri automatique des CV", 9, False),
             ("4. Outils et technologies", 14, True), ("Python, FastAPI", 9, False),
             ("5. Livrables attendus", 14, True), ("Prototype et rapport.", 9, False)],
        )
    )  # fmt: skip
    assert [(f.title, f.page, f.last_page) for f in reading.subjects] == [
        ("Assistant de recrutement fictif", 1, 2)
    ]


def test_a_contact_is_never_a_requirement_and_numbered_rubrics_are_known() -> None:
    from app.offers.extractor import CONTACT
    from app.offers.sections import heading_kind

    assert CONTACT.search("contact.fictif@example.org") and CONTACT.search("+216 20 123 456")
    assert not any(CONTACT.search(t) for t in ("Node.js", "ASP.NET", "ISO 50001", "Vue.js"))
    assert heading_kind("3. Objectifs et fonctionnalités") == "responsibilities"
    assert heading_kind("Stack & mots-clés") == "stack"
    assert heading_kind("1.1 Compétences nécessaires") == "requirements"
