"""Skill judge: known names pass, generic words fail, the rest is decided by the weights.

A fake embedder stands in for bge-m3: 'tool-like' terms get [1, 0], others [0, 1]. The
weights favour the first dimension, so the judge's verdicts are fully predictable.
"""

from pathlib import Path

import pytest

from app.extraction.models import CandidateProfile, Entry, Skill
from app.matching.judging import judge_cv, judge_offer
from app.matching.matcher import match
from app.matching.skill_judge import (
    SHAPE_FEATURES,
    WEIGHTS,
    SkillJudge,
    Weights,
    load_weights,
    probability,
    shape_features,
)
from app.matching.taxonomy import is_known_name
from app.offers.models import OfferProfile, Requirement
from app.semantic.embeddings import EmbeddingError

TOOLS = {"Bashly", "Zorbit", "Kraxon"}  # invented names: unknown to every lexicon


class FakeEmbedder:
    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.calls: list[list[str]] = []

    def embed(self, texts: list[str]) -> list[list[float]]:
        if self.fail:
            raise EmbeddingError("offline")
        self.calls.append(texts)
        return [[1.0, 0.0] if t in TOOLS else [0.0, 1.0] for t in texts]


WEIGHTS_2D = Weights(
    version="test",
    embedding_model="fake",
    coef=(6.0, -6.0, *([0.0] * len(SHAPE_FEATURES))),
    intercept=0.0,
    threshold=0.5,
)


def requirement(name: str, **extra: object) -> Requirement:
    return Requirement(
        name=name,
        category="technical",
        strength="mandatory",
        reason="test",
        source=f"- {name}",
        evidence=["o-l1"],
        **extra,
    )


def test_shape_features_are_bounded_and_spot_ocr_debris() -> None:
    for term in ("Python", "C#", "Node.js", "trame de réponse", "Ftd)", ""):
        row = shape_features(term)
        assert len(row) == len(SHAPE_FEATURES)
        assert all(0.0 <= x <= 1.0 for x in row)
    stray = SHAPE_FEATURES.index("stray_punctuation")
    assert shape_features("Ftd)")[stray] == 1.0
    assert shape_features("Python (3.12)")[stray] == 0.0


def test_probability_checks_dimensions() -> None:
    assert probability(WEIGHTS_2D, [1.0, 0.0, *([0.0] * 11)]) > 0.99
    with pytest.raises(ValueError):
        probability(WEIGHTS_2D, [1.0])


def test_is_known_name_accepts_taxonomy_and_aliases_not_generic_words() -> None:
    assert is_known_name("Python")
    assert is_known_name("JS")
    assert not is_known_name("Software")
    assert not is_known_name("Zorbit")


def test_judge_keeps_known_rejects_generic_and_scores_the_rest() -> None:
    embedder = FakeEmbedder()
    verdicts = SkillJudge(embedder, WEIGHTS_2D).judge(["Python", "Software", "Zorbit", "papier"])
    by_term = {v.term: v for v in verdicts}
    assert (by_term["Python"].kept, by_term["Python"].reason) == (True, "connu")
    assert (by_term["Software"].kept, by_term["Software"].reason) == (False, "generique")
    assert by_term["Zorbit"].kept and by_term["Zorbit"].reason == "juge"
    assert not by_term["papier"].kept
    assert embedder.calls == [["Zorbit", "papier"]]  # known and generic terms are not embedded


def test_judge_offer_removes_noise_and_scores_unknown_tools() -> None:
    profile = OfferProfile(
        requirements=[
            requirement("Python"),
            requirement("Kraxon"),
            requirement("catalogue de services"),
            requirement("Gcirert", unverified=True),  # OCR doubt: left to the cross-check
        ]
    )
    removed = judge_offer(profile, SkillJudge(FakeEmbedder(), WEIGHTS_2D))
    assert removed is not None
    assert [r.term for r in removed] == ["catalogue de services"]
    names = {r.name: r for r in profile.requirements}
    assert set(names) == {"Python", "Kraxon", "Gcirert"}
    assert names["Kraxon"].skill_score is not None and names["Kraxon"].skill_score > 0.5
    assert names["Python"].skill_score is None


def test_judge_cv_removes_noise_skills() -> None:
    profile = CandidateProfile(
        document_sha256="0" * 64,
        skills=[
            Skill(name="Docker", evidence=["p1-l1"]),
            Skill(name="Bashly", evidence=["p1-l2"]),
            Skill(name="Mobilité nationale", evidence=["p1-l3"]),
        ],
    )
    removed = judge_cv(profile, SkillJudge(FakeEmbedder(), WEIGHTS_2D))
    assert removed is not None and [r.term for r in removed] == ["Mobilité nationale"]
    assert [s.name for s in profile.skills] == ["Docker", "Bashly"]


def test_judge_is_skipped_when_embeddings_are_down() -> None:
    profile = OfferProfile(requirements=[requirement("catalogue de services")])
    assert judge_offer(profile, SkillJudge(FakeEmbedder(fail=True), WEIGHTS_2D)) is None
    assert [r.name for r in profile.requirements] == ["catalogue de services"]


def test_judged_tool_is_scored_by_the_matcher() -> None:
    cv = CandidateProfile(
        document_sha256="0" * 64,
        projects=[
            Entry(
                kind="projects",
                title="Outil interne",
                highlights=["Pipeline écrit avec Kraxon"],
                technologies=["Kraxon"],
                evidence=["p1-l5"],
            )
        ],
    )
    plain = match(OfferProfile(requirements=[requirement("Kraxon")]), cv)
    judged = match(OfferProfile(requirements=[requirement("Kraxon", skill_score=0.9)]), cv)
    assert not plain.assessable  # unknown name: bonus at most, never a requirement
    assert judged.assessable and judged.score > 0


def test_missing_weights_file_means_rules_only(tmp_path: Path) -> None:
    assert load_weights(tmp_path / "absent.json") is None
    assert WEIGHTS.is_file()  # the trained weights ship with the code


def test_offer_view_shows_what_the_judge_removed_and_kept() -> None:
    from app.offers.models import OfferExtraction, OfferTotals
    from app.offers.view import build_offer_result

    profile = OfferProfile(requirements=[requirement("Python"), requirement("Kraxon")])
    extraction = OfferExtraction(
        model="fake",
        prompt_version="t",
        status="completed",
        profile=profile,
        calls=[],
        totals=OfferTotals(
            llm_calls=0,
            cache_hits=0,
            prompt_tokens=0,
            completion_tokens=0,
            rejected_values=0,
            lexicon_additions=0,
            wall_ms=0,
        ),  # fmt: skip
    )
    assert build_offer_result(extraction, "o1", "/d").skill_judge is None  # nothing to show
    extraction.judged_out = (
        judge_offer(
            OfferProfile(requirements=[requirement("catalogue de services")]),
            SkillJudge(FakeEmbedder(), WEIGHTS_2D),
        )
        or []
    )
    judge_offer(profile, SkillJudge(FakeEmbedder(), WEIGHTS_2D))
    view = build_offer_result(extraction, "o1", "/d").skill_judge
    assert view is not None
    assert [t.term for t in view.removed] == ["catalogue de services"]
    assert [t.term for t in view.kept] == ["Kraxon"]


def test_administrative_constraints_are_never_kept_as_skills() -> None:
    embedder = FakeEmbedder()
    verdicts = SkillJudge(embedder, WEIGHTS_2D).judge(["Permis B", "Mobilite nationale"])
    assert [(v.kept, v.reason) for v in verdicts] == [(False, "contrainte"), (False, "contrainte")]
    assert embedder.calls == []
    profile = CandidateProfile(
        document_sha256="0" * 64, skills=[Skill(name="Permis B", evidence=["p1-l3"])]
    )
    removed = judge_cv(profile, SkillJudge(FakeEmbedder(), WEIGHTS_2D))
    assert removed is not None and [r.term for r in removed] == ["Permis B"]
    assert profile.skills == []
