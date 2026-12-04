"""ATS evaluation on a synthetic CV with deliberate errors (no LLM call)."""

from typing import Any

from fastapi.testclient import TestClient

from app.ats.engine import evaluate_ats
from app.ats.spelling import detect_language, language_issues, technology_spelling
from app.extraction.models import (
    CandidateProfile,
    DateRange,
    Entry,
    IdentityProfile,
    Language,
    LlmExtraction,
    SectionOutline,
    Skill,
)
from app.main import create_app
from app.offers.models import OfferExtraction, OfferProfile, Requirement
from app.offers.sections import text_lines

CV_TEXT = """Nadia Synthetique
nadia@example.com | +216 22 333 444
FORMATION
Cycle ingenieur en informatique industrielle (3e annee) - ENET-X, Sfax
EXPERIENCE
Stagiaire IA - Datalab, Sfax
juin 2025 - nov. 2025
Developpement d'un chatbot RAG avec Fast API, Langchain et Qdrant
Deploiement sur Kubernets et amelioration des performences du modele
COMPETENCES
Python, Pytorch, Javascript, K8s, Docker
LANGUES
Anglais B2"""

LINES = text_lines(CV_TEXT)
IDS = [line.id for line in LINES]


def outline(kind: str, first: int, last: int) -> SectionOutline:
    return SectionOutline(kind=kind, heading=kind.upper(), evidence=IDS[first : last + 1])


PROFILE = CandidateProfile(
    document_sha256="0" * 64,
    identity=IdentityProfile(
        full_name="Nadia Synthetique", email="nadia@example.com", phone="+216 22 333 444"
    ),
    outline=[
        outline("education", 2, 3),
        outline("experience", 4, 8),
        outline("skills", 9, 10),
        outline("languages", 11, 12),
    ],
    education=[
        Entry(
            kind="education",
            title="Cycle ingenieur en informatique industrielle (3e annee)",
            organization="ENET-X",
            location="Sfax",
            evidence=[IDS[3]],
        )
    ],
    experience=[
        Entry(
            kind="experience",
            title="Stagiaire IA",
            organization="Datalab",
            location="Sfax",
            dates=DateRange(raw="juin 2025 - nov. 2025", start="2025-06", end="2025-11"),
            description="Developpement d'un chatbot RAG avec Fast API, Langchain et Qdrant",
            highlights=["Deploiement sur Kubernets et amelioration des performences du modele"],
            technologies=["Fast API", "Langchain", "Qdrant"],
            evidence=IDS[5:9],
        )
    ],
    skills=[
        Skill(name=name, evidence=[IDS[10]])
        for name in ("Python", "Pytorch", "Javascript", "K8s", "Docker")
    ],
    languages=[Language(name="Anglais", level="B2", cefr="B2", evidence=[IDS[12]])],
)
EXTRACTION = LlmExtraction(
    model="fake",
    prompt_version="t",
    status="completed",
    profile=PROFILE,
    sections=[],
    totals={
        "sections": 0,
        "llm_sections": 0,
        "rules_sections": 0,
        "fallback_sections": 0,
        "llm_calls": 0,
        "cache_hits": 0,
        "provider_requests": 0,
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "rejected_values": 0,
        "wall_ms": 0,
    },  # fmt: skip
)


def requirement(name: str, strength: str, category: str = "technical", **extra: Any) -> Requirement:
    return Requirement(
        name=name,
        category=category,
        strength=strength,
        reason="test",
        source=name,
        evidence=["o-l1"],
        **extra,
    )


OFFER = OfferProfile(
    title="Generative AI Engineer Intern",
    education="Étudiant en école d'ingénieur (Bac+5)",
    requirements=[
        requirement("Python", "mandatory"),
        requirement("RAG", "mandatory"),
        requirement("Kubernetes", "mandatory"),
        requirement("LLM Evaluation", "mandatory"),
        requirement("FastAPI", "optional"),
        requirement("anglais", "mandatory", "language", level="courant"),
    ],
)


def test_technology_spelling_is_checked_against_official_names() -> None:
    issues, _ = technology_spelling(LINES)
    found = {(i.found, i.correct, i.kind) for i in issues}
    assert {
        ("Fast API", "FastAPI", "forme"),
        ("Langchain", "LangChain", "casse"),
        ("Kubernets", "Kubernetes", "faute_de_frappe"),
        ("Pytorch", "PyTorch", "casse"),
        ("Javascript", "JavaScript", "casse"),
    } <= found
    assert not any(i.found in {"Python", "Docker", "Qdrant", "K8s"} for i in issues)


def test_language_errors_skip_names_jargon_and_technologies() -> None:
    _, used = technology_spelling(LINES)
    issues = language_issues(LINES, {"nadia", "synthetique", "datalab", "sfax", "enet"}, used)
    words = {i.word.casefold(): (i.suggestion.casefold(), i.kind) for i in issues}
    assert words["developpement"] == ("développement", "accent")
    assert words["performences"] == ("performances", "orthographe")
    # English word, but a French word without its accent in a French CV.
    assert words["amelioration"] == ("amélioration", "accent")
    assert words["ingenierie" if "ingenierie" in words else "ingenieur"][1] == "accent"
    for clean in ("chatbot", "datalab", "sfax", "kubernets", "langchain", "rag"):
        assert clean not in words
    assert detect_language(LINES) == "fr"


def test_ats_v2_screening_with_an_offer() -> None:
    report = evaluate_ats(EXTRACTION, LINES, OFFER)
    hits = {h.term: h for h in report.keywords or []}
    assert report.ats_version == "ats-v2"
    assert hits["Python"].status == "trouve_litteral"
    assert hits["RAG"].lexical.evidence[0].section == "expérience"
    assert hits["RAG"].demonstrated  # named in the internship, not only in a list
    # K8s: no literal 'Kubernetes', but the same skill (alias): two independent indicators.
    k8s = hits["Kubernetes"]
    assert (k8s.lexical.found, k8s.normalized_match.found) == (False, True)
    assert (k8s.normalized_match.via, k8s.normalized_match.cv_form) == (
        "alias_ou_traduction",
        "K8s",
    )
    assert k8s.normalized_match.evidence[0].item == "skills[3]"
    assert hits["FastAPI"].normalized_match.via == "ecriture"  # written 'Fast API'
    assert hits["LLM Evaluation"].status == "non_trouve"
    criteria = {c.criterion: c.status for c in report.eligibility.criteria}
    assert criteria == {
        "education_level": "satisfait",  # cycle ingénieur = Bac+5, in progress
        "experience": "non_applicable",  # no minimum asked: never a failure
        "languages": "satisfait",  # B2 >= courant
        "mandatory_skills": "a_verifier",  # LLM Evaluation not found: NOT a rejection
        "constraints": "non_applicable",
    }
    assert report.eligibility.status == "a_verifier"
    scores = report.scores
    assert scores.lexical_match is not None and scores.normalized_match is not None
    assert scores.lexical_match < scores.normalized_match  # K8s, Fast API: normalized only
    assert (scores.mandatory_found, scores.mandatory_total) == (4, 5)
    assert any("LLM Evaluation" in tip for tip in report.recommendations)
    assert any("« K8s »" in tip for tip in report.recommendations)
    assert report.scores.readability == 100


def test_absent_keyword_is_never_a_rejection_but_a_written_gap_is() -> None:
    # Every skill missing: still 'a_verifier', never 'non_eligible'.
    nothing = OFFER.model_copy(
        update={"requirements": [requirement("Rust", "mandatory"), requirement("Go", "mandatory")]}
    )
    assert evaluate_ats(EXTRACTION, LINES, nothing).eligibility.status == "a_verifier"
    # A degree BELOW the one required, written in the CV, is a blocking gap.
    phd = OFFER.model_copy(update={"education": "Doctorat en informatique"})
    report = evaluate_ats(EXTRACTION, LINES, phd)
    assert report.eligibility.status == "non_eligible"
    education = next(c for c in report.eligibility.criteria if c.criterion == "education_level")
    assert education.blocking and education.evidence[0].item == "education[0]"


def test_language_missing_is_to_verify_and_lower_level_is_blocking() -> None:
    german = OFFER.model_copy(
        update={"requirements": [requirement("allemand", "mandatory", "language", level="B1")]}
    )
    status = {
        c.criterion: c.status for c in evaluate_ats(EXTRACTION, LINES, german).eligibility.criteria
    }
    assert status["languages"] == "a_verifier"  # not mentioned: unknown, not a failure
    c1 = OFFER.model_copy(
        update={"requirements": [requirement("English", "mandatory", "language", level="C1")]}
    )
    report = evaluate_ats(EXTRACTION, LINES, c1)  # CV: Anglais B2 (translation recognised)
    assert report.eligibility.status == "non_eligible"
    assert report.keywords and report.keywords[0].normalized_match.via == "alias_ou_traduction"


def test_constraints_are_shown_but_never_change_the_status() -> None:
    offer = OFFER.model_copy(
        update={
            "requirements": [requirement("Python", "mandatory")],
            "constraints": ["Permis B souhaité", "Disponible à partir de février 2027"],
        }
    )
    report = evaluate_ats(EXTRACTION, LINES, offer)
    constraint = next(c for c in report.eligibility.criteria if c.criterion == "constraints")
    assert constraint.status == "a_verifier" and not constraint.blocking
    assert report.eligibility.status == "eligible"


def test_equivalences_translations_and_contradictions() -> None:
    profile = PROFILE.model_copy(
        update={
            "skills": [
                Skill(name=n, evidence=[IDS[10]])
                for n in ("Traitement automatique du langage", "JS", "apprentissage automatique")
            ]
        }
    )
    extraction = EXTRACTION.model_copy(update={"profile": profile})
    offer = OFFER.model_copy(
        update={
            "requirements": [
                requirement("NLP", "mandatory"),
                requirement("JavaScript", "mandatory"),
                requirement("Machine Learning", "optional"),
                requirement("Java", "mandatory"),  # 'JavaScript' must NOT satisfy 'Java'
                requirement("R", "optional"),  # a one-letter skill must not match any 'r'
            ]
        }
    )
    hits = {h.term: h for h in evaluate_ats(extraction, LINES, offer).keywords or []}
    for term in ("NLP", "JavaScript", "Machine Learning"):
        assert hits[term].status == "trouve_normalise", term
        assert hits[term].normalized_match.via == "alias_ou_traduction"
    assert hits["Java"].status == "non_trouve"
    assert hits["R"].status == "non_trouve"


def test_keywords_come_from_the_cv_result_not_the_raw_text() -> None:
    # A term written in the raw text but absent from the extracted result is NOT found:
    # the ATS only reads what /cv/extract already verified.
    lines = [*LINES, LINES[-1].model_copy(update={"id": "o-l99", "text": "LLM Evaluation"})]
    hits = {h.term: h for h in evaluate_ats(EXTRACTION, lines, OFFER).keywords or []}
    assert hits["LLM Evaluation"].status == "non_trouve"
    skill = Skill(name="LLM Evaluation", evidence=[IDS[10]])
    profile = PROFILE.model_copy(update={"skills": [*PROFILE.skills, skill]})
    report = evaluate_ats(EXTRACTION.model_copy(update={"profile": profile}), LINES, OFFER)
    hit = next(h for h in report.keywords or [] if h.term == "LLM Evaluation")
    assert hit.status == "trouve_litteral"
    assert (hit.lexical.evidence[0].section, hit.lexical.evidence[0].line_ids) == (
        "compétences",
        [IDS[10]],
    )
    assert not hit.demonstrated  # only in the skills list


def test_cv_alone_and_offer_without_requirements() -> None:
    alone = evaluate_ats(EXTRACTION, LINES, None)
    assert alone.eligibility.status == "cv_seul" and alone.keywords is None
    empty = evaluate_ats(EXTRACTION, LINES, OfferProfile(title="Stage"))
    assert empty.eligibility.status == "offre_insuffisante"
    assert empty.eligibility.criteria == []  # nothing to filter: no failure invented


def test_two_columns_and_missing_contacts_lower_readability() -> None:
    lines = [line.model_copy(update={"column": 1 if i > 6 else 0}) for i, line in enumerate(LINES)]
    identity = PROFILE.identity.model_copy(update={"phone": None})
    profile = PROFILE.model_copy(update={"identity": identity})
    extraction = EXTRACTION.model_copy(update={"profile": profile})
    report = evaluate_ats(extraction, lines, None)
    statuses = {c.id: c.status for c in report.parsing}
    assert statuses["mise_en_page"] == "warning" and statuses["contacts"] == "warning"
    assert report.scores.readability == 80


def test_education_without_level_is_not_a_filter() -> None:
    offer = OFFER.model_copy(update={"education": "Étudiant en informatique"})
    criteria = {
        c.criterion: c.status for c in evaluate_ats(EXTRACTION, LINES, offer).eligibility.criteria
    }
    assert criteria["education_level"] == "non_applicable"


def test_language_checker_false_positives_and_recall() -> None:
    # False positives observed on the synthetic corpus: inflections, brands, jargon.
    clean = text_lines(
        "Ingénieure DevOps, application conteneurisée sur Fortinet\n"
        "Serverless et homelab, lauréate du datathon"
    )
    assert language_issues(clean, set(), set(), "fr") == []
    # True errors: accents, one-letter typos, in French and English.
    typos = text_lines("Une experiance de developpement : databse, enviroment et managment")
    found = {i.word: i.suggestion for i in language_issues(typos, set(), set(), "fr")}
    assert found == {
        "experiance": "expérience",
        "developpement": "développement",
        "databse": "database",
        "enviroment": "environment",
        "managment": "management",
    }


def test_ats_api() -> None:
    app = create_app()
    cv_id = app.state.analyses.put(EXTRACTION, {line.id: line for line in LINES})
    offer_id = app.state.offers.put(
        OfferExtraction(
            model="fake",
            prompt_version="t",
            status="completed",
            profile=OFFER,
            calls=[],
            totals={
                "llm_calls": 0,
                "cache_hits": 0,
                "prompt_tokens": 0,
                "completion_tokens": 0,
                "rejected_values": 0,
                "lexicon_additions": 0,
                "wall_ms": 0,
            },  # fmt: skip
        ),
        {},
    )
    with TestClient(app) as test:
        body = test.post("/api/v1/ats", json={"cv_id": cv_id, "offer_id": offer_id}).json()
        assert body["ats_version"] == "ats-v2"
        assert body["eligibility"]["status"] == "a_verifier"
        assert body["scores"]["technology_spelling_issues"] >= 5
        alone = test.post("/api/v1/ats", json={"cv_id": cv_id}).json()
        assert alone["eligibility"]["status"] == "cv_seul" and "keywords" not in alone
        assert test.post("/api/v1/ats", json={"cv_id": "x"}).status_code == 404


def test_a_substring_is_never_the_same_skill() -> None:
    # Found by scripts/evaluate_ats: 'JavaScript' used to satisfy 'Java' (substring).
    profile = PROFILE.model_copy(
        update={"skills": [Skill(name="JavaScript", evidence=[IDS[10]])], "experience": []}
    )
    offer = OFFER.model_copy(update={"requirements": [requirement("Java", "mandatory")]})
    report = evaluate_ats(EXTRACTION.model_copy(update={"profile": profile}), LINES, offer)
    assert report.keywords and report.keywords[0].status == "non_trouve"
    assert report.eligibility.status == "a_verifier"
