"""Offer analysis: sections, mandatory/optional rules, verification, API (synthetic data)."""

import json
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.llm.gateway import LlmGateway
from app.llm.routing import CascadeRouter
from app.llm.types import Completion, CompletionRequest
from app.main import create_app
from app.offers.extractor import extract_offer, with_stack_rule
from app.offers.sections import segment, strength_of, text_lines

OFFER = """Stage PFE – Ingénieur IA (H/F)
Datanova – Sfax, Tunisie
Stage de 6 mois, hybride

Qui sommes-nous ?
Datanova analyse des données bancaires.

Vos missions :
- Construire un assistant RAG avec LangChain et Qdrant
- Déployer avec Docker
- Présenter les résultats

Profil recherché :
- Étudiant en école d'ingénieur (Bac+5) en informatique
- 2 ans d'expérience en Python appréciés
- Maîtrise de Python et SQL
- Français et anglais obligatoires, allemand souhaité
- Esprit d'équipe

Atouts :
- Bonne maîtrise de Kubernetes
- MLflow serait un plus

Ce que nous offrons :
- Tickets restaurant, MacBook et licence Jira
"""


def line(text: str) -> Any:
    return text_lines(text)[0]


@pytest.mark.parametrize(
    ("text", "name", "kind", "expected"),
    [
        ("React (obligatoire)", "React", "other", "mandatory"),
        ("TypeScript (souhaité)", "TypeScript", "requirements", "optional"),
        ("Français et arabe obligatoires, anglais souhaité", "arabe", "other", "mandatory"),
        ("Français et arabe obligatoires, anglais souhaité", "anglais", "other", "optional"),
        ("Docker, Kubernetes serait un plus", "Docker", "requirements", "optional"),
        ("Compétences appréciées : Python, DAX", "DAX", "other", "optional"),
        ("Python, SQL", "SQL", "requirements", "mandatory"),
        ("Bonne maîtrise de Kubernetes", "Kubernetes", "preferred", "optional"),
        ("Vous maîtrisez Linux et Git", "Git", "header", "mandatory"),
        ("Déployer avec Docker", "Docker", "responsibilities", "mentioned"),
        ("Docker", "Docker", "header", None),
    ],
)
def test_strength_comes_from_the_offer_words(
    text: str, name: str, kind: Any, expected: str | None
) -> None:
    assert strength_of(name, line(text), kind)[0] == expected


def test_sections_are_found_from_headings() -> None:
    kinds = [(s.kind, s.heading) for s in segment(text_lines(OFFER))]
    assert kinds == [
        ("header", None),
        ("company", "Qui sommes-nous ?"),
        ("responsibilities", "Vos missions"),
        ("requirements", "Profil recherché"),
        ("preferred", "Atouts"),
        ("benefits", "Ce que nous offrons"),
    ]


def item(name: str, category: str = "technical", strength: str = "unspecified") -> dict[str, str]:
    return {"name": name, "category": category, "strength": strength}


class Model:
    """Returns plausible drafts, including mistakes the verification must catch."""

    name = "fake"

    def __init__(self) -> None:
        self.headings: list[str] = []

    def complete(self, request: CompletionRequest) -> Completion:
        content = request.messages[1].content
        task = content.split("\n", 1)[0]
        heading = content.split("\n", 2)[1] if "Section heading" in content else ""
        self.headings.append(heading)
        body: dict[str, Any]
        if task == "TASK: header":
            body = {
                "title": "Ingénieur IA",
                "company": "Datanova",
                "location": "Sfax, Tunisie",
                "contract_type": "Stage",
                "duration": "6 mois",
                "work_mode": "hybride",
                "experience": None,
                "education": "Bac+5 en informatique",  # rewritten: not in the source
            }
        elif "Vos missions" in heading:
            body = {"items": [item("LangChain"), item("Docker"), item("Présenter", "other")]}
        elif "Profil" in heading:
            body = {
                "items": [
                    item("Python", strength="mandatory"),
                    item("SQL"),
                    item("français", "language"),
                    item("anglais", "language"),
                    item("allemand", "language"),
                    item("Esprit d'équipe", "soft_skill"),
                    item("Profil recherché", "other"),  # the heading
                    item("TensorFlow"),  # invented
                    item("6 mois", "other"),  # from another section
                ]
            }
        else:
            body = {"items": [item("Kubernetes"), item("MLflow")]}
        return Completion(content=json.dumps(body))


def test_extraction_is_verified_and_classified() -> None:
    model = Model()
    extraction = extract_offer(text_lines(OFFER), LlmGateway(model, "fake"))
    profile = extraction.profile
    assert (profile.title, profile.company, profile.location) == (
        "Ingénieur IA",
        "Datanova",
        "Sfax, Tunisie",
    )
    # The rewritten degree is rejected; the code copies the source line instead.
    assert profile.education == "Étudiant en école d'ingénieur (Bac+5) en informatique"
    assert profile.experience == "2 ans d'expérience en Python appréciés"
    assert profile.experience_years_min == 2
    strengths = {r.name: r.strength for r in profile.requirements}
    assert strengths == {
        "LangChain": "mentioned",
        "Docker": "mentioned",
        "Qdrant": "mentioned",  # lexicon safety net
        "Python": "mandatory",  # 'Missions' would say mentioned; 'Profil' wins
        "SQL": "mandatory",
        "français": "mandatory",
        "anglais": "mandatory",
        "allemand": "optional",
        "Esprit d'équipe": "mandatory",
        "Kubernetes": "optional",  # 'maîtrise' under 'Atouts' stays optional
        "MLflow": "optional",
    }
    languages = {r.name: r.category for r in profile.requirements if r.category == "language"}
    assert set(languages) == {"français", "anglais", "allemand"}
    rejected = {(r.value, r.reason) for call in extraction.calls for r in call.rejections}
    assert {
        ("Bac+5 en informatique", "not_in_source"),
        ("Profil recherché", "is_heading"),
        ("TensorFlow", "not_in_source"),
        ("6 mois", "not_in_source"),  # not in this section
        ("Présenter", "mission_verb"),
    } <= rejected
    # Company presentation and benefits cost no requirement call; nor does the title zone.
    assert not any("Qui sommes" in h or "offrons" in h for h in model.headings)
    assert extraction.totals.llm_calls == 5  # 4 extraction calls + the review agent


def client(settings: Settings | None = None) -> TestClient:
    app = create_app(settings)
    app.state.llm = CascadeRouter([LlmGateway(Model(), "fake")])
    app.state.vision = None  # never call a real VLM from the tests
    return TestClient(app)


def test_offer_api_returns_lists_and_details() -> None:
    with client() as test:
        response = test.post("/api/v1/offers/extract", data={"text": OFFER})
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["mandatory_skills"] == ["Python", "SQL"]
        assert body["preferred_skills"] == ["Kubernetes", "MLflow"]
        assert body["project_technologies"] == ["LangChain", "Docker", "Qdrant"]
        assert body["education_requirements"] == [
            "Étudiant en école d'ingénieur (Bac+5) en informatique"
        ]
        assert body["responsibilities"][0] == "Construire un assistant RAG avec LangChain et Qdrant"
        assert body["deliverables"] == []  # the offer names none: nothing invented
        assert body["languages"][2] == {"name": "allemand", "strength": "optional"}
        assert body["position"]["experience"] == "2 ans d'expérience en Python appréciés"
        assert body["position"]["min_years"] == 2
        details = test.get(body["details_url"], params={"ref": "kubernetes"}).json()
        assert details["requirement"]["reason"] == "section: preferred"
        assert details["requirement"]["source"] == "- Bonne maîtrise de Kubernetes"
        assert test.get(body["details_url"], params={"ref": "Rust"}).status_code == 404
        assert test.post("/api/v1/offers/extract", data={"text": "  "}).status_code == 422


def test_offer_text_length_is_bounded() -> None:
    with client(Settings(offer_max_characters=100)) as test:
        response = test.post("/api/v1/offers/extract", data={"text": OFFER})
        assert response.status_code == 413


def offer_pdf() -> bytes:
    import pymupdf

    with pymupdf.open() as pdf:
        page, y = pdf.new_page(), 40.0
        for text in OFFER.splitlines():
            if text.strip():
                page.insert_text((40, y), text, fontsize=9, fontname="helv")
            y += 13
        return bytes(pdf.tobytes())


def test_text_and_pdf_types_give_the_same_requirements() -> None:
    with client() as test:
        # Swagger sends an empty string for the unselected file field: it must be ignored.
        texte = test.post(
            "/api/v1/offers/extract",
            data={"source_type": "texte", "text": OFFER},
            files={"file": ("", b"", "application/octet-stream")},
        )
        pdf = test.post(
            "/api/v1/offers/extract",
            data={"source_type": "pdf"},
            files={"file": ("offre.pdf", offer_pdf(), "application/pdf")},
        )
    assert texte.status_code == pdf.status_code == 200, (texte.text, pdf.text)
    assert (texte.json()["source_type"], pdf.json()["source_type"]) == ("texte", "pdf")
    keys = ("mandatory_skills", "preferred_skills", "project_technologies")
    assert [texte.json()[k] for k in keys] == [pdf.json()[k] for k in keys]


def test_deliverables_are_copied_from_a_section_or_a_label() -> None:
    from app.offers.extractor import deliverables

    expected = ["Code source", "Guide d'installation", "Rapport de PFE"]
    section = segment(
        text_lines("Livrables :\n- Code source\n- Guide d'installation\n- Rapport de PFE")
    )
    assert deliverables(section) == expected
    inline = segment(
        text_lines(
            "Missions :\n- Développer une application web\n"
            "Livrables : code source, guide d'installation et rapport de PFE"
        )
    )
    assert deliverables(inline) == expected
    # A sentence is not split into fragments.
    sentence = segment(
        text_lines(
            "Livrables :\nUn prototype déployé, testé et documenté sur le cloud de l'entreprise"
        )
    )
    assert len(deliverables(sentence)) == 1


def test_source_type_must_match_the_field_sent() -> None:
    with client() as test:
        url = "/api/v1/offers/extract"
        pdf_file = {"file": ("offre.pdf", offer_pdf(), "application/pdf")}
        cases = [
            ({"source_type": "pdf"}, None, "missing_file"),
            ({"source_type": "pdf", "text": "Python"}, pdf_file, "type_mismatch"),
            ({"source_type": "texte", "text": "Python"}, pdf_file, "type_mismatch"),
            ({"source_type": "texte"}, None, "missing_text"),
            ({"source_type": "word", "text": "Python"}, None, "unknown_source_type"),
        ]
        for data, files, code in cases:
            response = test.post(url, data=data, files=files)
            assert response.status_code == 422, (data, response.text)
            assert response.json()["detail"]["code"] == code
        schema = test.get("/openapi.json").json()["paths"][url]["post"]["requestBody"]
        properties = schema["content"]["multipart/form-data"]["schema"]["properties"]
        assert properties["source_type"]["enum"] == ["texte", "pdf", "image"]


CARD = """#AI-PROJECT
Copilote IA pour les propositions commerciales
Description
Le copilote s'appuie sur le catalogue de services et produit une trame de réponse.
Objectifs
• Importer et analyser les appels d'offres
Technologies
n8n, LangGraph, FastAPI
Durée 6 mois · Plateforme Web · Profils 2 stagiaires BAC+5
"""


def test_project_card_headings_and_footer() -> None:
    # Synthetic '#AI-PROJECT' card, as read on a screenshot: plain one-word headings.
    # No skills section on the card: its stack stays mandatory (ADR-030, ADR-052).
    sections = [(s.kind, s.heading) for s in with_stack_rule(segment(text_lines(CARD)))]
    assert ("responsibilities", "Description") in sections  # tools named there: mentioned
    assert ("responsibilities", "Objectifs") in sections
    assert ("requirements", "Technologies") in sections
    assert sections[-1] == ("conditions", None)  # 'Durée 6 mois · ...' is no mission


def test_description_nouns_are_not_skills_but_stack_is_mandatory() -> None:
    from app.matching.taxonomy import requirement_kind

    for phrase in ("catalogue de services", "trame de réponse", "Copilote IA", "Plateforme Web"):
        assert requirement_kind(phrase) == "unknown", phrase
    for tool in ("n8n", "LangGraph", "FastAPI", "LLM Evaluation", "RAG"):
        assert requirement_kind(tool) == "technology", tool
    assert requirement_kind("BAC+5") == "generic"


def test_stack_list_items_are_read_even_outside_the_lexicon() -> None:
    from app.offers.extractor import _stack_net

    cut = with_stack_rule(segment(text_lines(CARD)))
    stack = next(s for s in cut if s.heading == "Technologies")
    added = _stack_net(stack, known={"fastapi"})
    assert [(r.name, r.strength) for r in added] == [
        ("n8n", "mandatory"),  # in no lexicon: read from the list itself
        ("LangGraph", "mandatory"),
    ]
    description = next(s for s in segment(text_lines(CARD)) if s.heading == "Description")
    assert _stack_net(description, set()) == []  # a sentence section is no stack


def test_card_missions_skip_the_description_and_join_wrapped_lines() -> None:
    from app.offers.extractor import _degree_segment, _mission_lines

    wrapped = CARD.replace(
        "• Importer et analyser les appels d'offres",
        "• Importer et analyser les appels d'offres\nreçus par l'équipe",
    )
    assert _mission_lines(segment(text_lines(wrapped))) == [
        "Importer et analyser les appels d'offres reçus par l'équipe"
    ]
    footer = "Durée 6 mois - Plateforme Web : Profils 2 stagiaires BAC+5"
    assert _degree_segment(footer) == "Profils 2 stagiaires BAC+5"
    assert _degree_segment("Bac+5 en informatique") == "Bac+5 en informatique"


def test_common_word_tools_need_their_capital_and_never_mean_a_dashboard() -> None:
    from app.extraction.grounding import is_common_word_use

    assert is_common_word_use("tableau", "- Mettre en place un tableau de bord de suivi")
    assert is_common_word_use("Tableau", "Tableau de bord des ventes")  # fixed phrase
    assert is_common_word_use("spark", "a spark of curiosity")
    assert not is_common_word_use("Tableau", "- Tableau, Power BI")
    assert not is_common_word_use("Tableau", "tableaux de bord sous Tableau")
    assert not is_common_word_use("python", "- maîtrise de python")  # not in the list


DASHBOARD = """Stage Data
Missions
- Mettre en place un tableau de bord de suivi des requêtes
- Visualiser les ventes avec Tableau
Compétences requises
- Python
"""


def test_lexicon_and_model_skip_the_word_tableau() -> None:
    from app.offers.extractor import _lexicon

    missions = next(s for s in segment(text_lines(DASHBOARD)) if s.kind == "responsibilities")
    added = _lexicon(missions, set())
    assert [(r.name, r.source) for r in added] == [
        ("Tableau", "- Visualiser les ventes avec Tableau")
    ]
    only_dashboard = DASHBOARD.replace("- Visualiser les ventes avec Tableau\n", "")

    class TableauModel:
        name = "fake"

        def complete(self, request: CompletionRequest) -> Completion:
            if request.messages[1].content.startswith("TASK: header"):
                return Completion(content=json.dumps({k: None for k in (
                    "title", "company", "location", "contract_type", "duration", "work_mode",
                    "experience", "education",
                )}))  # fmt: skip
            return Completion(content=json.dumps({"items": [item("Tableau"), item("Python")]}))

    extraction = extract_offer(text_lines(only_dashboard), LlmGateway(TableauModel(), "fake"))
    names = [r.name for r in extraction.profile.requirements]
    assert "Tableau" not in names and "Python" in names
    rejected = [(j.value, j.reason) for call in extraction.calls for j in call.rejections]
    assert ("Tableau", "not_a_skill") in rejected
