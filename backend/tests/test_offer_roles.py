"""Section-role agent (ADR-052): headings outside the vocabulary named by a local model,
checked by code. Synthetic subject sheets only."""

import json
from typing import Any

from app.llm.gateway import LlmGateway
from app.llm.routing import CascadeRouter
from app.llm.types import Completion, CompletionRequest
from app.offers.extractor import _named, deliverables, extract_offer, with_stack_rule
from app.offers.roles import candidates, read_roles
from app.offers.sections import segment, text_lines

SHEET = """Moteur de recommandation de formations
Le défi :
Les employés ne trouvent pas les formations adaptées à leur poste.
Ce que tu vas faire :
- Analyser l'historique des inscriptions
- Concevoir un moteur de recommandation avec scikit-learn
Ton bagage :
- Python
Vos réalisations :
- Déployer le service
- Rédiger la documentation
Attendus en fin de stage : un prototype, un rapport
Durée : 6 mois"""

ROLES = {
    "Le défi": "context",
    "Ce que tu vas faire": "missions",
    "Ton bagage": "required_skills",
    "Vos réalisations": "deliverables",  # wrong on purpose: the lines are tasks
    "Attendus en fin de stage": "deliverables",
}


class RoleModel:
    """Answers the role call from a label -> role table, plus mistakes to be caught."""

    name = "fake"

    def __init__(self, roles: dict[str, str], extra: list[dict[str, Any]] | None = None):
        self.roles = roles
        self.extra = extra or []
        self.role_calls = 0

    def complete(self, request: CompletionRequest) -> Completion:
        content = request.messages[-1].content
        if content.startswith("HEADINGS"):
            self.role_calls += 1
            answer = []
            for row in content.splitlines()[1:]:
                number, label, _ = (part.strip() for part in row.split("|", 2))
                if label in self.roles:
                    answer.append({"id": int(number), "role": self.roles[label]})
            return Completion(content=json.dumps({"roles": answer + self.extra}))
        if content.startswith("TASK: header"):
            return Completion(content=json.dumps({"title": None}))
        return Completion(content=json.dumps({"items": []}))


def test_candidates_are_unknown_headings_and_labels_only() -> None:
    labels = [c.label for c in candidates(text_lines(SHEET))]
    assert labels == list(ROLES)  # 'Durée : 6 mois' is a known practical line
    tasks = {c.label: c.tasks for c in candidates(text_lines(SHEET))}
    assert tasks["Vos réalisations"] and tasks["Ce que tu vas faire"]
    assert not tasks["Le défi"] and not tasks["Ton bagage"]


def test_known_headings_ask_nothing() -> None:
    model = RoleModel({})
    known = "Titre\nMissions :\n- Développer une API\nProfil recherché :\n- Python"
    reading = read_roles(text_lines(known), CascadeRouter([LlmGateway(model, "fake")]))
    assert model.role_calls == 0 and reading.roles == {} and reading.records == []


def test_roles_are_checked_before_use() -> None:
    model = RoleModel(ROLES, extra=[{"id": 99, "role": "missions"}])  # names no candidate
    reading = read_roles(text_lines(SHEET), CascadeRouter([LlmGateway(model, "fake")]))
    assert reading.roles["vos realisations"] == "responsibilities"  # infinitives: tasks
    assert reading.named["Vos réalisations"] == "missions"
    assert reading.roles["attendus en fin de stage"] == "deliverables"
    assert len(reading.roles) == len(ROLES)
    kinds = [
        (s.kind, s.heading) for s in with_stack_rule(segment(text_lines(SHEET), reading.roles))
    ]
    assert ("responsibilities", "Ce que tu vas faire") in kinds
    assert ("requirements", "Ton bagage") in kinds
    assert ("company", "Le défi") in kinds
    assert deliverables(segment(text_lines(SHEET), reading.roles)) == ["Prototype", "Rapport"]


def test_a_role_outside_the_list_is_refused() -> None:
    model = RoleModel({"Le défi": "salary"})  # not a role: the whole answer is refused
    reading = read_roles(text_lines(SHEET), CascadeRouter([LlmGateway(model, "fake")]))
    assert reading.roles == {}


def test_offer_extraction_uses_the_roles_and_counts_the_call() -> None:
    model = RoleModel(ROLES)
    extraction = extract_offer(text_lines(SHEET), LlmGateway(model, "fake"))
    assert extraction.profile.responsibilities[:2] == [
        "Analyser l'historique des inscriptions",
        "Concevoir un moteur de recommandation avec scikit-learn",
    ]
    assert extraction.section_roles["Ton bagage"] == "required_skills"
    assert [c.task for c in extraction.calls].count("roles") == 1
    without = extract_offer(text_lines(SHEET), LlmGateway(RoleModel(ROLES), "fake"), roles=False)
    assert without.section_roles == {} and without.profile.responsibilities == []


def test_a_tool_is_a_name_a_mission_verb_is_not() -> None:
    assert _named("Flutter", "- Développer une application avec Flutter")
    assert not _named("Collecter", "- Collecter et nettoyer les documents")
    assert not _named("chatbot", "- Construire un chatbot RAG")
    assert not _named("Classer automatiquement", "Classer automatiquement les avis.")
