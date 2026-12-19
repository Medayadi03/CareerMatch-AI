"""Review agent, code checks and discussion (ADR-055). Synthetic offer; fake local model."""

import json
from typing import Any

import pytest

from app.llm.gateway import LlmGateway
from app.llm.routing import CascadeRouter
from app.llm.types import Completion, CompletionRequest
from app.offers import nlp
from app.offers.models import OfferProfile, Requirement
from app.offers.review import review
from app.offers.sections import segment, text_lines

OFFER = """Assistant RAG pour la documentation
Missions :
- Collecter les documents et construire un chatbot avec LangChain
- Déployer le service avec Docker
Profil recherché :
- Python
- Kotlinx Serialization
Durée : 6 mois"""


class Agents:
    """Reviewer and extractor answers, scripted; counts the discussion calls."""

    name = "fake"

    def __init__(self, issues: list[dict[str, str]], answers: list[dict[str, Any]]) -> None:
        self.issues, self.answers = issues, answers
        self.discussions = 0

    def complete(self, request: CompletionRequest) -> Completion:
        content = request.messages[-1].content
        if content.startswith("LINES"):
            return Completion(content=json.dumps({"issues": self.issues}))
        self.discussions += 1
        return Completion(content=json.dumps({"answers": self.answers}))


def profile() -> OfferProfile:
    def skill(name: str, strength: str, source: str) -> Requirement:
        return Requirement(
            name=name,
            category="technical",
            strength=strength,
            reason="test",
            source=source,
            evidence=["o-l1"],
        )

    return OfferProfile(
        title="Assistant RAG pour la documentation",
        requirements=[
            skill("Python", "mandatory", "- Python"),
            skill("LangChain", "mentioned", "- Collecter les documents et construire un chatbot"),
            skill("chatbot", "mentioned", "- Collecter les documents et construire un chatbot"),
        ],
        responsibilities=["Collecter les documents et construire un chatbot avec LangChain"],
    )


def run(issues: list[dict[str, str]], answers: list[dict[str, Any]] | None = None) -> Any:
    agents = Agents(issues, answers or [])
    offer = profile()
    sections = segment(text_lines(OFFER))
    checked, records = review(offer, sections, CascadeRouter([LlmGateway(agents, "fake")]))
    return offer, checked, records, agents


def line_of(text: str) -> str:
    sections = segment(text_lines(OFFER))
    lines = [line for s in sections for line in s.lines]
    return f"L{next(i for i, line in enumerate(lines, 1) if text in line.text)}"


def test_a_confirmed_missing_skill_is_added_from_its_line_with_the_offer_s_strength() -> None:
    offer, checked, records, agents = run(
        [{"kind": "missing_skill", "value": "Docker", "line": line_of("Docker")}]
    )
    docker = next(r for r in offer.requirements if r.name == "Docker")
    assert docker.strength == "mentioned" and docker.source == "- Déployer le service avec Docker"
    assert checked.issues[0].check == "confirmed" and checked.issues[0].applied
    assert agents.discussions == 0 and len(records) == 1  # nothing uncertain: no discussion


def test_issues_the_source_contradicts_are_refuted() -> None:
    offer, checked, _, _ = run(
        [
            {"kind": "missing_skill", "value": "Kubernetes", "line": line_of("Docker")},
            {"kind": "missing_skill", "value": "Python", "line": line_of("- Python")},
            {"kind": "not_a_skill", "value": "Python", "line": line_of("- Python")},
            {"kind": "missing_mission", "value": "x", "line": line_of("- Python")},
            {"kind": "wrong_title", "value": "x", "line": line_of("Docker")},
            {"kind": "missing_skill", "value": "Docker", "line": "L99"},
        ]
    )
    assert [i.check for i in checked.issues] == ["refuted"] * 6
    assert not any(i.applied for i in checked.issues)
    assert [r.name for r in offer.requirements] == ["Python", "LangChain", "chatbot"]


def test_a_missing_mission_line_of_a_missions_section_is_copied() -> None:
    offer, checked, _, _ = run(
        [{"kind": "missing_mission", "value": "x", "line": line_of("Docker")}]
    )
    assert offer.responsibilities[-1] == "Déployer le service avec Docker"
    assert checked.issues[0].applied


def test_uncertain_points_are_discussed_and_applied_only_when_the_extractor_agrees() -> None:
    point = {"kind": "missing_skill", "value": "Kotlinx Serialization", "line": line_of("Kotlinx")}
    offer, checked, records, agents = run(
        [point], [{"id": 1, "decision": "reject", "reason": "not_named"}]
    )
    assert agents.discussions == 1 and len(records) == 2
    assert checked.discussed and checked.issues[0].check == "uncertain"
    assert not checked.issues[0].applied and checked.issues[0].answer == "reject (not_named)"
    assert all(r.name != "Kotlinx Serialization" for r in offer.requirements)
    offer, checked, _, _ = run(
        [point], [{"id": 1, "decision": "accept", "reason": "named_in_line"}]
    )
    added = next(r for r in offer.requirements if r.name == "Kotlinx Serialization")
    assert added.strength == "mandatory" and checked.issues[0].applied  # 'Profil recherché'


@pytest.mark.skipif(not nlp.shared().available, reason="spaCy model missing")
def test_a_common_noun_taken_as_a_skill_is_removed_on_spacy_s_word() -> None:
    offer, checked, _, _ = run(
        [{"kind": "not_a_skill", "value": "chatbot", "line": line_of("Collecter")}]
    )
    assert checked.issues[0].check == "confirmed" and "spaCy" in checked.issues[0].evidence
    assert all(r.name != "chatbot" for r in offer.requirements)


def test_a_broken_reviewer_answer_changes_nothing() -> None:
    offer, checked, _, _ = run([{"kind": "rewrite_everything", "value": "x", "line": "L1"}])
    assert checked.issues == [] and len(offer.requirements) == 3
