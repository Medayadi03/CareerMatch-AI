"""Evaluation gate and learning agent (ADR-057): replayed answers, regression check,
proposals from errors, learned rules applied by the extraction. Synthetic data only."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path

import pytest

from app.llm.providers import ProviderError
from app.llm.replay import ReplayProvider
from app.llm.types import ChatMessage, Completion, CompletionRequest
from app.offers import extractor, learned
from app.offers.learned import LearnedRules, LearnedTerm
from app.offers.sections import segment, text_lines
from scripts.eval_gate import compare, metrics
from scripts.eval_learn import apply, learn


def _request(text: str) -> CompletionRequest:
    return CompletionRequest(
        model="m", messages=[ChatMessage(role="user", content=text)], max_tokens=50
    )


class _Model:
    name = "fake"

    def __init__(self) -> None:
        self.calls = 0

    def complete(self, request: CompletionRequest) -> Completion:
        self.calls += 1
        return Completion(content='{"a": 1}', prompt_tokens=3)


def test_recorded_answers_are_replayed_exactly_and_a_new_question_is_a_miss(
    tmp_path: Path,
) -> None:
    store = tmp_path / "c.json"
    model = _Model()
    recorder = ReplayProvider(store, "record", model)
    assert recorder.complete(_request("une offre")).content == '{"a": 1}'
    assert recorder.save() == 1

    replay = ReplayProvider(store, "replay")
    assert replay.complete(_request("une offre")).prompt_tokens == 3
    with pytest.raises(ProviderError, match="replay_miss"):
        replay.complete(_request("une autre offre"))
    assert replay.misses == 1 and model.calls == 1
    # Answers not used by the last run are dropped from the cassette.
    rerun = ReplayProvider(store, "record", model)
    rerun.complete(_request("nouvelle question"))
    assert rerun.save() == 1
    assert len(json.loads(store.read_text(encoding="utf-8"))) == 1


def test_the_gate_flags_a_drop_a_rising_trap_rate_and_a_lost_metric() -> None:
    baseline = {"any": 0.95, "header": 1.0, "trap_rate": 0.0, "missions": 0.9}
    current = {"any": 0.948, "header": 0.9, "trap_rate": 0.1}
    problems = compare(baseline, current, tolerance=0.005)
    assert problems == [
        "header: 1.0 -> 0.9",
        "trap_rate: 0.0 -> 0.1 (lower is better)",
        "missions: no longer measured (was 0.9)",
    ]
    assert compare(baseline, {**baseline, "any": 0.97}, 0.005) == []


def test_only_measured_fields_are_gated() -> None:
    empty = {"tp": 0, "fp": 0, "fn": 0, "f1": 1.0}
    summary = {"any": {"tp": 3, "fp": 1, "fn": 0, "f1": 0.857}, "missions": empty}
    assert metrics(summary | {"trap_rate": 0.0}) == {"any": 0.857, "trap_rate": 0.0}


CORPUS = {
    "corpus": "dev-x",
    "offers": [
        {
            "id": "c1",
            "text": "Audit web\nCompétences :\n- Zorvex Scan\n- Python\nVisite du site prévue",
            "gold": {"mandatory": ["Zorvex Scan", "Python"], "optional": [], "mentioned": []},
        },
        {
            "id": "c2",
            "text": "Data\n- Docker serait un plus\n- Statistique",
            "gold": {"mandatory": ["Statistique"], "optional": ["Docker"], "mentioned": []},
        },
    ],
}


def _report(errors: dict[str, dict[str, object]]) -> dict[str, object]:
    return {"per_offer": [{"id": case, "errors": e} for case, e in errors.items()]}


def test_each_error_becomes_a_proposal_or_a_manual_item_never_a_silent_rule() -> None:
    report = _report(
        {
            "c1": {
                "mandatory": {"missed": ["Zorvex Scan"], "extra": ["Visite du site prévue"]},
            },
            "c2": {
                "optional": {"missed": ["Docker"], "extra": []},
                "mandatory": {"missed": [], "extra": ["Docker", "Statistique"]},
            },
        }
    )
    learning = learn({"dev-x": report}, {"dev-x": CORPUS})
    proposals = {(p["action"], p["term"]): p for p in learning["proposals"]}
    assert set(proposals) == {
        ("add_skill", "Zorvex Scan"),
        ("add_not_skill", "Visite du site prévue"),
    }
    assert proposals[("add_skill", "Zorvex Scan")]["evidence"] == "- Zorvex Scan"
    details = [m["detail"] for m in learning["manual"]]
    assert "Docker: mandatory au lieu de optional" in details  # strength, not a word list
    assert any("Statistique" in d and "ailleurs" in d for d in details)


def test_accepted_proposals_are_written_with_their_origin(tmp_path: Path) -> None:
    path = tmp_path / "learned.json"
    path.write_text('{"skills": [], "not_skills": []}', encoding="utf-8")
    proposals = [
        {"action": "add_skill", "term": "Zorvex Scan", "learned_from": "dev-x/c1"},
        {"action": "add_not_skill", "term": "Visite", "learned_from": "dev-x/c1"},
    ]
    assert apply(proposals, only={"zorvex scan"}, path=path) == 1
    assert apply(proposals, only=None, path=path) == 1  # the first one is not added twice
    rules = learned.load(path)
    assert [t.term for t in rules.skills] == ["Zorvex Scan"]
    assert rules.skills[0].learned_from == "dev-x/c1"
    assert [t.term for t in rules.not_skills] == ["Visite"]


@pytest.fixture
def taught(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    rules = LearnedRules(
        skills=[LearnedTerm(term="Zorvex Scan", learned_from="dev-x/c1")],
        not_skills=[LearnedTerm(term="Visite du site", learned_from="dev-x/c1")],
    )
    monkeypatch.setattr(learned, "rules", lambda: rules)
    learned.skill_patterns.cache_clear()
    yield
    learned.skill_patterns.cache_clear()


@pytest.mark.usefixtures("taught")
def test_learned_rules_are_applied_by_the_extraction() -> None:
    sections = segment(text_lines("Audit\nPrérequis :\n- Maîtrise de Zorvex Scan\n- Python"))
    section = next(s for s in sections if s.kind == "requirements")
    added = extractor._learned_net(section, known={"python"})
    assert [(r.name, r.strength) for r in added] == [("Zorvex Scan", "mandatory")]
    assert added[0].reason.startswith("learned (dev-x/c1)")
    assert extractor._learned_net(section, known={"zorvex scan"}) == []
    assert learned.is_not_skill("visite du site") and not learned.is_not_skill("Python")


def test_a_new_case_is_refused_with_personal_data_and_added_unreviewed(tmp_path: Path) -> None:
    from scripts.eval_add_case import add, personal_data

    assert personal_data("Contact : jean.test@example.org") == ["adresse e-mail"]
    assert personal_data("Appeler le +216 20 123 456") == ["numéro de téléphone"]
    assert personal_data("Stage de 6 mois, Python, 2027") == []
    corpus = tmp_path / "offers.json"
    corpus.write_text('{"corpus": "x", "offers": []}', encoding="utf-8")
    add(corpus, {"id": "sv09", "reviewed": False, "text": "t", "gold": {}})
    with pytest.raises(SystemExit):
        add(corpus, {"id": "sv09", "reviewed": False, "text": "t", "gold": {}})
    assert json.loads(corpus.read_text(encoding="utf-8"))["offers"][0]["reviewed"] is False
