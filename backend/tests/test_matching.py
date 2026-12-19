"""CV <-> offer matching: statuses, score, domains, grounded review (synthetic profiles)."""

import json
from datetime import date
from typing import Any

from fastapi.testclient import TestClient

from app.extraction.models import (
    CandidateProfile,
    DateRange,
    Entry,
    IdentityProfile,
    Language,
    LlmExtraction,
    Skill,
)
from app.llm.gateway import LlmGateway
from app.llm.routing import CascadeRouter
from app.llm.types import Completion, CompletionRequest
from app.main import create_app
from app.matching.matcher import experience_months, match
from app.matching.recruiter import build_facts, review
from app.offers.models import OfferExtraction, OfferProfile, Requirement


def requirement(name: str, strength: str, category: str = "technical", **extra: Any) -> Requirement:
    return Requirement(
        name=name,
        category=category,
        strength=strength,
        reason="test",
        source=f"- {name}",
        evidence=["o-l1"],
        **extra,
    )


OFFER = OfferProfile(
    title="Ingénieur IA",
    company="Datanova",
    experience="1 an d'expérience",
    experience_years_min=1,
    education="Bac+5 en informatique",
    requirements=[
        requirement("Python", "mandatory"),
        requirement("Deep Learning", "mandatory"),
        requirement("TensorFlow", "mandatory"),
        requirement("Kubernetes", "mandatory"),
        requirement("SQL", "optional"),
        requirement("Airflow", "optional"),
        requirement("Docker", "mentioned"),
        requirement("anglais", "mandatory", "language", level="courant"),
        requirement("esprit d'équipe", "mandatory", "soft_skill"),
    ],
)

CV = CandidateProfile(
    document_sha256="0" * 64,
    identity=IdentityProfile(full_name="Nadia Synthetique", headline="Élève ingénieure"),
    experience=[
        Entry(
            kind="experience",
            title="Stagiaire IA",
            organization="Datalab",
            dates=DateRange(raw="juin 2025 - août 2025", start="2025-06", end="2025-08"),
            highlights=["Entraînement d'un modèle de vision avec PyTorch"],
            technologies=["PyTorch", "Python"],
            evidence=["p1-l5"],
        ),
        Entry(  # overlapping period: counted once
            kind="experience",
            title="Assistante recherche",
            dates=DateRange(raw="août 2025 - sept. 2025", start="2025-08", end="2025-09"),
            evidence=["p1-l8"],
        ),
    ],
    projects=[
        Entry(
            kind="projects",
            title="API de prédiction",
            highlights=["Service déployé avec Docker"],
            evidence=["p1-l10"],
        )
    ],
    education=[
        Entry(
            kind="education",
            title="Cycle ingénieur",
            organization="ENET-X",
            technologies=["SQL"],
            evidence=["p1-l12"],
        )
    ],
    skills=[
        Skill(name="Python", evidence=["p1-l14"]),
        Skill(name="k8s", assertion="learning", evidence=["p1-l14"]),
    ],
    languages=[Language(name="Anglais", level="B2", cefr="B2", evidence=["p1-l16"])],
)


def test_each_requirement_gets_its_strongest_cv_evidence() -> None:
    report = match(OFFER, CV, today=date(2026, 12, 2))
    status = {r.canonical: (r.status, r.via) for r in report.requirements}
    assert status == {
        "Python": ("used", []),  # in an experience, not only in the skills list
        "Deep Learning": ("via_domain", ["PyTorch"]),  # field practised with a tool
        "TensorFlow": ("transferable", ["PyTorch"]),  # same family
        "Kubernetes": ("learning", []),  # alias 'k8s', declared as being learned
        "SQL": ("listed", []),  # studied in the degree
        "Airflow": ("missing", []),
        "Docker": ("used", []),  # found in a project description
    }
    python = next(r for r in report.requirements if r.canonical == "Python")
    assert python.evidence[0].label == "« Stagiaire IA » @ Datalab (juin 2025 - août 2025)"
    assert report.languages[0].status == "met"  # B2 >= 'courant'
    assert report.soft_skills_to_check == ["esprit d'équipe"]  # not scored
    # mandatory: Python 1 + DL .8 + TF .7 (PyTorch practised) + K8s .3 + anglais 1 = 3.8 / 5
    assert (report.mandatory.covered, report.mandatory.total) == (3.8, 5)
    # main domain = Intelligence artificielle: title 'Ingénieur IA' (3) + Deep Learning and
    # TensorFlow (3 + 3, via Deep Learning -> ML -> IA); those two count x1.5.
    # requirements: Python 3*1 + DL 4.5*.8 + TF 4.5*.7 + K8s 3*.3 + SQL 1*.6 + Airflow 0
    # + Docker .5*1 + anglais 3*1 = 14.75 / 20.5 = 72 %
    # domains: Langages 3, Deep Learning 6, DevOps 3.5 practised; databases 1 declared (0.5);
    # data engineering 1 absent -> 13 / 14.5 = 90 %
    assert report.main_domain == "Intelligence artificielle"
    assert (report.requirement_score, report.domain_alignment) == (72, 90)
    # no missions in this offer: (0.65 * 72.0 + 0.25 * 89.7) / 0.9 = 76.9
    assert report.score == 77
    assert report.verdict == "fort"  # 77 >= 75: the practised twin tool is no longer weak
    assert report.experience.candidate_months == 4  # June-September, overlap merged
    assert report.experience.status == "below"
    domains = {d.domain: d.candidate for d in report.domains}
    assert domains["Deep Learning"] == "pratiqué"
    assert domains["Data engineering"] == "absent"


def test_missing_most_mandatory_requirements_caps_the_verdict() -> None:
    offer = OfferProfile(
        requirements=[requirement(n, "mandatory") for n in ("Rust", "Kafka", "Scala")]
        + [requirement(n, "optional") for n in ("Python", "PyTorch")]
    )
    report = match(offer, CV, today=date(2026, 12, 2))
    assert report.mandatory.covered < report.mandatory.total / 2
    assert report.verdict in {"partiel", "faible"}


def test_experience_months_counts_current_jobs_until_today() -> None:
    profile = CandidateProfile(
        document_sha256="0" * 64,
        experience=[
            Entry(
                kind="experience",
                title="Alternance",
                dates=DateRange(raw="sept. 2026 - présent", start="2026-09", is_current=True),
                evidence=["p1-l1"],
            )
        ],
    )
    assert experience_months(profile, today=date(2026, 12, 2)) == 4


def point(text: str, *facts: str) -> dict[str, Any]:
    return {"text": text, "facts": list(facts)}


class Reviewer:
    """A fluent reviewer that also invents, cites unknown facts and contradicts facts."""

    name = "fake"

    def __init__(self) -> None:
        self.prompt = ""

    def complete(self, request: CompletionRequest) -> Completion:
        self.prompt = request.messages[1].content
        facts = dict(line.split(" ", 1) for line in self.prompt.splitlines() if line[:1] == "F")
        find = {name: key for key, text in facts.items() for name in ("Python", "TensorFlow")
                if f"] {name} —" in text}  # fmt: skip
        body = {
            "summary": [
                "Profil solide en Python et Deep Learning.",
                "Absence de pratique de PyTorch.",  # contradicts: PyTorch is practised
            ],
            "strengths": [
                point("Python pratiqué en stage chez Datalab.", find["Python"]),
                point("Excellente maîtrise de Spark.", find["Python"]),  # Spark: not in facts
                point("Bon niveau général.", "F99"),  # unknown fact
            ],
            "gaps": [
                point(
                    "TensorFlow absent, outil proche PyTorch.", find["TensorFlow"]
                ),  # right: PyTorch is the substitute
                point("Pas de projet avec Python.", find["Python"]),  # contradicts the facts
            ],
            "advice": [point("Construire un pipeline Airflow.", find["Python"])],
            "interview_questions": [
                point("Comment avez-vous choisi PyTorch ?", find["TensorFlow"])
            ],
        }
        return Completion(content=json.dumps(body), prompt_tokens=420, completion_tokens=180)


def test_review_keeps_only_grounded_points() -> None:
    report = match(OFFER, CV, today=date(2026, 12, 2))
    model = Reviewer()
    result, sheet = review(report, OFFER, CV, LlmGateway(model, "fake"))
    assert "Nadia" not in model.prompt  # facts only: no name, no raw CV text
    assert sheet in model.prompt
    assert result.status == "completed"
    assert result.summary == "Profil solide en Python et Deep Learning."
    assert [p.text for p in result.strengths] == ["Python pratiqué en stage chez Datalab."]
    assert [p.text for p in result.gaps] == ["TensorFlow absent, outil proche PyTorch."]
    assert [p.text for p in result.advice] == ["Construire un pipeline Airflow."]
    reasons = sorted((r.section, r.reason) for r in result.rejected)
    assert reasons == [
        ("gaps", "contradicts_facts"),
        ("strengths", "unknown_fact"),
        ("strengths", "unsupported_mention"),
        ("summary", "contradicts_facts"),
    ]


def test_fact_sheet_is_compact() -> None:
    report = match(OFFER, CV, today=date(2026, 12, 2))
    sheet, facts = build_facts(report, OFFER, CV)
    assert len(sheet) < 2500  # a few hundred tokens, instead of the full CV and offer
    assert any("TensorFlow — absent ; outil proche : PyTorch" in text for text in facts.values())


class Unavailable:
    name = "down"

    def complete(self, request: CompletionRequest) -> Completion:
        from app.llm.providers import ProviderError

        raise ProviderError("provider_unreachable")


def test_unavailable_model_gives_a_deterministic_review() -> None:
    report = match(OFFER, CV, today=date(2026, 12, 2))
    result, _ = review(report, OFFER, CV, LlmGateway(Unavailable(), "down"))
    assert result.status == "fallback"
    assert result.summary.startswith(f"Score {report.score}/100")
    assert any("Python" in p.text for p in result.strengths)


def test_match_api_uses_stored_analyses() -> None:
    app = create_app()
    app.state.llm = CascadeRouter([LlmGateway(Reviewer(), "fake")])
    cv_id = app.state.analyses.put(
        LlmExtraction(
            model="fake",
            prompt_version="t",
            status="completed",
            profile=CV,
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
        ),
        {},
    )
    offer_id = app.state.offers.put(
        OfferExtraction(
            model="fake",
            prompt_version="t",
            status="degraded",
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
        body = test.post("/api/v1/match", json={"cv_id": cv_id, "offer_id": offer_id}).json()
        assert body["offer"] == "Ingénieur IA — Datanova"
        assert body["skills"]["mandatory"][1] == {
            "skill": "Deep Learning",
            "status": "pratiqué via le domaine",
            "kind": "domain",
            "assessed": True,
            "via": ["PyTorch"],
            "evidence": ["« Stagiaire IA » @ Datalab (juin 2025 - août 2025)"],
        }
        assert body["warnings"] == [
            "offre : extraction « degraded », score possiblement sous-estimé"
        ]
        assert body["review"]["strengths"] == ["Python pratiqué en stage chez Datalab."]
        # Step 10: the ATS screen and the senior signals travel with the review.
        assert body["ats"]["eligibility"] == body["review"]["eligibility"]
        # Python, Deep Learning, TensorFlow, Kubernetes, anglais; 'esprit d'équipe' is
        # searched and shown but not counted, as in the match score (2026-12-07)
        assert body["ats"]["mandatory_total"] == 5
        assert [e["ref"] for e in body["senior"]["entries"]][:1] == ["experience[0]"]
        details = test.get(body["details_url"]).json()
        assert details["ats"]["ats_version"] == "ats-v2"
        assert details["fact_sheet"].startswith("OFFRE : Ingénieur IA — Datanova")
        assert len(details["review"]["rejected"]) == 4
        missing = test.post("/api/v1/match", json={"cv_id": "x", "offer_id": offer_id})
        assert missing.status_code == 404


def test_alternatives_count_once_and_one_option_is_enough() -> None:
    from app.offers.extractor import alternative_segments

    line = "- Backend : Rust, Python ou Scala"
    assert alternative_segments("Maîtrise de Python et SQL ou NoSQL") == ["SQL ou NoSQL"]
    assert alternative_segments("Python, Docker et Kubernetes") == []
    group = [
        requirement(n, "mandatory", group="alt-1").model_copy(update={"source": line})
        for n in ("Rust", "Python", "Scala")
    ]
    offer = OfferProfile(requirements=[*group, requirement("Kafka", "mandatory")])
    report = match(offer, CV, today=date(2026, 12, 2))
    kept = {r.canonical: r for r in report.requirements}
    assert set(kept) == {"Python", "Kafka"}  # one line for the group, the best option
    assert sorted(kept["Python"].alternatives) == ["Rust", "Scala"]
    assert (report.mandatory.covered, report.mandatory.total) == (1, 2)  # not 1 / 4
