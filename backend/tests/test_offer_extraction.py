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
from app.offers.extractor import extract_offer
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
    assert extraction.totals.llm_calls == 4


def client(settings: Settings | None = None) -> TestClient:
    app = create_app(settings)
    app.state.llm = CascadeRouter([LlmGateway(Model(), "fake")])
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
