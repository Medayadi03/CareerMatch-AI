"""Offer entity classification and skill normalization (cases observed on offer-eval-v2)."""

import pytest

from app.matching.taxonomy import normalize_skill
from app.offers.entities import classify, constraint_text, is_degree_field, normalized_name
from app.offers.extractor import _parts, deliverables
from app.offers.prompts import LIST_SEPARATOR, output_budget
from app.offers.sections import segment, strength_of, text_lines


@pytest.mark.parametrize(
    ("name", "category", "expected"),
    [
        ("développement", "technical", "generic"),
        ("outils de développement", "technical", "generic"),
        ("programming fundamentals", "technical", "generic"),
        ("modern tools and technologies", "technical", "generic"),
        ("API", "technical", "generic"),
        ("tests", "technical", "generic"),
        ("Développer", "technical", "mission_verb"),
        ("technical reports", "technical", "deliverable"),
        ("rapports d'audit", "technical", "deliverable"),
        ("convention de stage", "other", "constraint"),
        ("driving licence", "soft_skill", "constraint"),
        ("Computer science student", "domain", "qualification"),
        ("Bonne connaissance des", "technical", "fragment"),
        ("and/or", "technical", "fragment"),
        ("Python, SQL, etc", "technical", "fragment"),
        # Real skills stay skills.
        ("unit tests", "technical", "skill"),
        ("REST", "technical", "skill"),
        ("Power BI", "technical", "skill"),
        ("esprit d'analyse", "soft_skill", "skill"),
        ("anglais", "language", "skill"),
    ],
)
def test_classify(name: str, category: str, expected: str) -> None:
    assert classify(name, category) == expected


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("Python 3", "Python"),
        ("JS", "JavaScript"),
        ("Traitement automatique du langage", "NLP"),
        ("Natural Language Processing", "NLP"),
        ("grands modèles de langage", "LLM"),
        ("Vision par ordinateur", "Computer Vision"),
        ("sécurité informatique", "Cybersécurité"),
        ("English", "anglais"),
        ("communication skills", "communication"),
        ("Connaissances en Docker", "Docker"),
        ("pipeline RAG", "RAG"),
        ("Hugging Face Transformers", "Hugging Face"),
        ("Spring Boot 3", "Spring Boot"),
        ("esprit d'analyse", "esprit d'analyse"),  # unknown: kept as written
    ],
)
def test_normalization(name: str, expected: str) -> None:
    assert normalized_name(name) == expected


def test_normalization_never_invents_a_mapping() -> None:
    assert normalize_skill("Quarkus") == "Quarkus"
    assert normalize_skill("Java") == "Java"  # not JavaScript


def test_degree_field_versus_listed_skill() -> None:
    assert is_degree_field("- Formation Bac+5 en sécurité informatique", "sécurité informatique")
    assert is_degree_field("Master in Computer Science", "Computer Science")
    assert not is_degree_field("Étudiant en informatique, maîtrise de Python", "Python")


def test_constraint_text_drops_bullets_and_labels() -> None:
    assert constraint_text("- Mobilité nationale requise.") == "Mobilité nationale requise"
    assert constraint_text("Conditions : Permis B souhaité") == "Permis B souhaité"


def test_deliverables_in_a_sentence() -> None:
    sections = segment(
        text_lines(
            "Offre de stage. Les livrables attendus sont le code source, un guide "
            "d'installation et le rapport de PFE. Le candidat doit maîtriser Python."
        )
    )
    assert deliverables(sections) == ["Code source", "Guide d'installation", "Rapport de PFE"]


def test_task_clause_names_tools_not_requirements() -> None:
    line = text_lines("Le stagiaire concevra une API REST avec FastAPI et une interface React.")[0]
    assert strength_of("FastAPI", line, "header") == ("mentioned", "cue: le stagiaire")


def test_one_paragraph_offer_gets_an_output_budget_by_length() -> None:
    # A paragraph is ONE line: counted by characters, otherwise the answer is truncated.
    assert output_budget("requirements", 1, 600) > output_budget("requirements", 1, 0)
    assert output_budget("requirements", 1, 0) >= 200


def test_dense_skill_list_gets_a_budget_by_items() -> None:
    # 160 characters but ~20 requirements: 571 output tokens measured, 500 allowed before.
    line = (
        "- Technologies : Python, Ragas / DeepEval, Langfuse, LangChain / LangGraph, Qdrant, "
        "Ollama / vLLM, MLflow, CI (GitLab CI / GitHub Actions), Superset ou Grafana"
    )
    separators = len(LIST_SEPARATOR.findall(line))
    assert separators >= 12
    assert output_budget("requirements", 4, 324, separators + 4) >= 571 + 100
    assert output_budget("requirements", 4, 324) == output_budget("requirements", 4, 324, 0)


def test_dense_requirement_section_is_split_by_whole_lines() -> None:
    # 61 tools in 3 lines timed out as one call (measured 2026-12-11): one call per line here.
    tools = ", ".join(f"Outil{i}" for i in range(20))
    offer = "Profil recherché\n" + "\n".join(f"- Technologies {n} : {tools}" for n in range(3))
    section = next(s for s in segment(text_lines(offer)) if s.lines)
    parts = _parts(section)
    assert [len(p.lines) for p in parts] == [1, 1, 1]
    assert all(p.heading == section.heading and p.kind == section.kind for p in parts)
    short = next(s for s in segment(text_lines("Profil recherché\n- Python\n- Docker")) if s.lines)
    assert _parts(short) == [short]
