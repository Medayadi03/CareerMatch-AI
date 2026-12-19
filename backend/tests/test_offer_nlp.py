"""spaCy reading of offers (ADR-053), with the installed fr_core_news_sm. Synthetic lines."""

import pytest

from app.offers import nlp
from app.offers.extractor import _title_not_company, _written_as_name
from app.offers.models import OfferProfile, OfferRejection
from app.offers.roles import _tasks
from app.offers.sections import text_lines

pytestmark = pytest.mark.skipif(not nlp.shared().available, reason="spaCy model missing")


def test_mission_verbs_and_common_nouns_are_not_names_tools_are() -> None:
    assert nlp.term_role("Collecter", "- Collecter et nettoyer les documents internes") == "verb"
    assert nlp.term_role("chatbot", "- Construire un chatbot RAG avec LangChain") == "common"
    assert nlp.term_role("Flutter", "- Développer une application mobile avec Flutter") == "name"
    line = "- Comparer un modèle classique (scikit-learn) et un modèle Transformers"
    assert nlp.term_role("modèle Transformers", line) == "name"
    assert nlp.term_role("modèle classique", line) == "common"
    # 'Tableau' is a BI tool, but 'tableau de bord' written in lower case is a dashboard
    dashboard = "- Présenter les résultats dans un tableau de bord Streamlit"
    assert nlp.term_role("tableau de bord", dashboard) == "common"
    assert not _written_as_name("notification", "- Réserver une salle et recevoir une notification")


def test_tasks_open_on_an_infinitive_deliverables_do_not() -> None:
    assert nlp.opens_on_infinitive("- Déployer le service")  # PROPN without the carrier
    assert nlp.opens_on_infinitive("Rédiger la documentation")
    assert nlp.opens_on_infinitive("- Code source documenté") is False
    assert nlp.opens_on_infinitive("Prototype déployé") is False
    assert _tasks(text_lines("- Déployer le service\n- Rédiger la documentation"))
    assert not _tasks(text_lines("- Code source documenté\n- Rapport de fin de stage"))


def test_english_text_is_left_to_the_rules() -> None:
    assert nlp.opens_on_infinitive("- Build the OCR pipeline with the team") is None
    assert nlp.term_role("pipeline", "Build the OCR pipeline with the team") is None


def test_taxonomy_skills_are_entities_and_not_people() -> None:
    entities = nlp.named_entities("Construire un chatbot RAG avec LangChain et scikit-learn à Sfax")
    assert ("LangChain", "SKILL") in entities and ("scikit-learn", "SKILL") in entities
    assert ("Sfax", "LOC") in entities


def test_a_subject_title_given_as_the_company_becomes_the_title() -> None:
    lines = text_lines("Plateforme de suivi des colis\nVOTRE QUOTIDIEN\n- Développer une API")
    profile = OfferProfile(company="Plateforme de suivi des colis")
    rejections: list[OfferRejection] = []
    _title_not_company(profile, lines, rejections)
    assert profile.company is None and profile.title == "Plateforme de suivi des colis"
    assert rejections[0].reason == "is_title"
    real = OfferProfile(company="Datanova recrute à Sfax")
    _title_not_company(real, text_lines("Datanova recrute à Sfax\nMissions"), [])
    assert real.company == "Datanova recrute à Sfax"  # a name (entity) in it: kept
