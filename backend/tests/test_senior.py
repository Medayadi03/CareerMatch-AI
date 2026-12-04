"""Step 10: the senior recruiter consumes the ATS v2 screen and deterministic signals."""

import json
from datetime import date
from typing import Any

from app.ats.engine import evaluate_ats
from app.ats.models import AtsReport
from app.extraction.models import (
    CandidateProfile,
    DateRange,
    Entry,
    IdentityProfile,
    LlmExtraction,
    Skill,
)
from app.llm.gateway import LlmGateway
from app.llm.providers import ProviderError
from app.llm.types import Completion, CompletionRequest
from app.matching.matcher import match
from app.matching.recruiter import (
    build_facts,
    contradiction_check,
    contradicts_eligibility,
    review,
)
from app.matching.senior import senior_signals
from app.offers.models import OfferProfile, Requirement
from app.offers.sections import text_lines


def requirement(name: str, strength: str) -> Requirement:
    return Requirement(
        name=name, category="technical", strength=strength, reason="test",
        source=f"- {name}", evidence=["o-l1"],
    )  # fmt: skip


class Unavailable:
    name = "down"

    def complete(self, request: CompletionRequest) -> Completion:
        raise ProviderError("provider_unreachable")


TOTALS = {
    "sections": 0, "llm_sections": 0, "rules_sections": 0, "fallback_sections": 0,
    "llm_calls": 0, "cache_hits": 0, "provider_requests": 0, "prompt_tokens": 0,
    "completion_tokens": 0, "rejected_values": 0, "wall_ms": 0,
}  # fmt: skip

PROFILE = CandidateProfile(
    document_sha256="0" * 64,
    identity=IdentityProfile(github="github.com/exemple"),
    experience=[
        Entry(
            kind="experience",
            title="Stagiaire backend",
            organization="Fictiva",
            dates=DateRange(raw="juin 2025 - août 2025", start="2025-06", end="2025-08"),
            highlights=[
                "J'ai développé une API FastAPI déployée sur Kubernetes, tests unitaires avec "
                "pytest, latence réduite de 40 %"
            ],
            technologies=["FastAPI", "Kubernetes"],
            evidence=["p1-l4"],
        )
    ],
    projects=[
        Entry(
            kind="projects",
            title="Chatbot",
            highlights=["Développement d'un chatbot avec Python"],  # a noun: no contribution
            evidence=["p1-l8"],
        )
    ],
    skills=[
        Skill(name="Python", evidence=["p1-l10"]),
        Skill(name="Docker", evidence=["p1-l10"]),  # never used in an entry
        Skill(name="communication", evidence=["p1-l10"]),  # soft skill: not a coherence gap
    ],
)

TARGET = OfferProfile(
    title="Stage backend",
    education=None,
    experience="3 ans d'expérience",
    experience_years_min=3,
    constraints=["Convention de stage obligatoire"],
    requirements=[
        requirement("Python", "mandatory"),
        requirement("K8s", "mandatory"),
        requirement("FastAPI", "optional"),
    ],
)


def _ats(profile: CandidateProfile, offer: OfferProfile) -> AtsReport:
    extraction = LlmExtraction(
        model="t", prompt_version="t", status="completed", profile=profile, sections=[],
        totals=TOTALS,
    )  # fmt: skip
    return evaluate_ats(extraction, text_lines("CV synthétique"), offer)


def test_signals_read_contribution_depth_and_figures_per_entry() -> None:
    ats = _ats(PROFILE, TARGET)
    signals = senior_signals(PROFILE, ats, match(TARGET, PROFILE, today=date(2026, 12, 4)))
    internship, project = signals.entries
    assert internship.ref == "experience[0]"
    assert set(internship.requirements) == {"Kubernetes", "FastAPI"}
    assert internship.contribution == "j'ai"
    assert internship.depth == ["déploiement", "tests"]
    assert internship.metrics == ["40 %"]
    assert project.requirements == ["Python"]
    assert project.contribution is None  # 'Développement d'un…' describes, does not claim
    assert signals.unused_skills == ["Docker"]  # communication: not checkable in a project
    assert signals.wording == ["Kubernetes (offre : K8s)"]
    assert signals.links == ["GitHub"]


def test_fact_sheet_carries_the_ats_screen_once() -> None:
    report = match(TARGET, PROFILE, today=date(2026, 12, 4))
    ats = _ats(PROFILE, TARGET)
    signals = senior_signals(PROFILE, ats, report)
    sheet, facts = build_facts(report, TARGET, PROFILE, ats, signals)
    assert "ÉLIGIBILITÉ ATS : non éligible" in sheet
    texts = list(facts.values())
    assert any(t.startswith("[critère bloquant] expérience : non satisfait") for t in texts)
    assert any(t.startswith("[contraintes à confirmer") for t in texts)
    assert not any(t.startswith("[expérience]") for t in texts)  # one source per fact
    assert any("[preuve] expérience « Stagiaire backend »" in t for t in texts)
    assert any("contribution personnelle non écrite" in t for t in texts)
    assert any(t.startswith("[cohérence]") and "Docker" in t for t in texts)
    assert len(sheet) < 2500


def test_eligibility_claims_are_checked_against_the_ats() -> None:
    assert contradicts_eligibility("Le candidat est éligible au poste.", "non_eligible")
    assert contradicts_eligibility("Le candidat n'est pas éligible.", "a_verifier")
    assert not contradicts_eligibility("Le candidat n'est pas éligible.", "non_eligible")
    assert not contradicts_eligibility("Son éligibilité dépend du diplôme.", "non_eligible")
    assert not contradicts_eligibility("Le candidat est éligible.", None)


class Scripted:
    name = "scripted"

    def __init__(self, body: dict[str, Any]) -> None:
        self.body = body
        self.prompt = ""

    def complete(self, request: CompletionRequest) -> Completion:
        self.prompt = request.messages[1].content
        return Completion(content=json.dumps(self.body), prompt_tokens=500, completion_tokens=200)


def test_review_cannot_contradict_the_eligibility() -> None:
    report = match(TARGET, PROFILE, today=date(2026, 12, 4))
    ats = _ats(PROFILE, TARGET)
    signals = senior_signals(PROFILE, ats, report)
    model = Scripted(
        {
            "summary": [
                "Le candidat est éligible et solide en FastAPI.",  # ATS: non_eligible
                "L'expérience datée est inférieure aux 3 ans demandés.",
            ],
            "strengths": [{"text": "FastAPI pratiqué en stage, déployé.", "facts": ["F2"]}],
            "gaps": [],
            "advice": [{"text": "Remplit tous les critères, rien à changer.", "facts": ["F1"]}],
            "interview_questions": [],
        }
    )
    result, sheet = review(
        report, TARGET, PROFILE, LlmGateway(model, "scripted"), ats=ats, signals=signals
    )
    assert "ÉLIGIBILITÉ ATS" in model.prompt
    assert result.eligibility == "non_eligible"
    assert result.summary == "L'expérience datée est inférieure aux 3 ans demandés."
    assert [p.text for p in result.strengths] == ["FastAPI pratiqué en stage, déployé."]
    assert sorted((r.section, r.reason) for r in result.rejected) == [
        ("advice", "contradicts_eligibility"),
        ("summary", "contradicts_eligibility"),
    ]


def test_fallback_review_states_the_eligibility() -> None:
    report = match(TARGET, PROFILE, today=date(2026, 12, 4))
    ats = _ats(PROFILE, TARGET)
    result, _ = review(
        report, TARGET, PROFILE, LlmGateway(Unavailable(), "down"), ats=ats,
        signals=senior_signals(PROFILE, ats, report),
    )  # fmt: skip
    assert result.status == "fallback"
    assert result.eligibility == "non_eligible"
    assert result.summary.endswith("Éligibilité ATS : non éligible.")


def test_without_ats_the_review_is_unchanged() -> None:
    report = match(TARGET, PROFILE, today=date(2026, 12, 4))
    sheet, facts = build_facts(report, TARGET, PROFILE)
    assert "ÉLIGIBILITÉ ATS" not in sheet
    assert any(t.startswith("[expérience] demandée") for t in facts.values())


def test_only_tools_after_the_negation_are_claimed_missing() -> None:
    # Phrasings observed in the recruiter-v3 campaign (experiments/match-eval-v1-4b-*).
    contradicts = contradiction_check(match(TARGET, PROFILE, today=date(2026, 12, 4)))
    assert not contradicts(
        "Forte expérience en Kubernetes et FastAPI, mais aucun résultat chiffré."
    )
    assert not contradicts("Le projet Kubernetes manque de détail sur la contribution personnelle.")
    assert contradicts("Absence de projet avec Kubernetes.")
    assert contradicts("Bonne maîtrise de Python, mais pas de FastAPI en pratique.")
