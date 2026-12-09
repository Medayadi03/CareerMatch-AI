"""Semantic matching (3.2): BM25, hybrid retrieval, reranking, statuses, ESCO, API."""

import zlib
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.extraction.models import (
    CandidateProfile,
    Entry,
    LlmExtraction,
    Skill,
)
from app.main import create_app
from app.matching import esco
from app.matching.matcher import match
from app.offers.models import OfferExtraction, OfferProfile, Requirement
from app.semantic.bm25 import Bm25
from app.semantic.embeddings import EmbeddingError
from app.semantic.engine import semantic_report
from app.semantic.passages import cv_passages
from app.semantic.retrieval import hybrid_search

# A tiny meaning space: one axis per concept, so cosine is predictable.
CONCEPTS = {
    "vision": ("vision", "image", "images", "opencv", "cnn"),
    "web": ("react", "javascript", "frontend", "site"),
    "python": ("python", "pandas"),
    "cloud": ("kubernetes", "k8s", "helm", "orchestration"),
}


class FakeEmbedder:
    model = "fake-embed"

    def __init__(self) -> None:
        self.calls = 0

    def embed(self, texts: list[str]) -> list[list[float]]:
        self.calls += 1
        vectors = []
        for text in texts:
            low = text.lower()
            vector = [float(sum(word in low for word in words)) for words in CONCEPTS.values()]
            # A text outside the concepts gets its own axis: unrelated texts stay orthogonal.
            other = [0.0] * 64
            if not any(vector):
                other[zlib.crc32(low.encode()) % 64] = 1.0
            vectors.append(vector + other)
        return vectors


class DownEmbedder:
    model = "down"

    def embed(self, texts: list[str]) -> list[list[float]]:
        raise EmbeddingError("embeddings_unreachable_or_timeout")


def requirement(name: str, strength: str = "mandatory") -> Requirement:
    return Requirement(
        name=name, category="technical", strength=strength, reason="test",
        source=f"- {name}", evidence=["o-l1"],
    )  # fmt: skip


PROFILE = CandidateProfile(
    document_sha256="0" * 64,
    projects=[
        Entry(
            kind="projects",
            title="Tri de déchets",
            highlights=["Classification d'images avec un CNN"],
            evidence=["p1-l4"],
        ),
        Entry(
            kind="projects",
            title="Analyse de ventes",
            highlights=["Nettoyage des données avec Python et pandas"],
            technologies=["Python"],
            evidence=["p1-l7"],
        ),
    ],
    skills=[
        Skill(name="Python", evidence=["p1-l9"]),
        Skill(name="Helm", evidence=["p1-l9"]),
        Skill(name="React", evidence=["p1-l9"]),
    ],
)
OFFER = OfferProfile(
    requirements=[
        requirement("Python"),
        requirement("Computer Vision"),
        requirement("Kubernetes", "optional"),
        requirement("Angular", "optional"),
    ]
)


def test_bm25_ranks_shared_words_and_ignores_unrelated_passages() -> None:
    index = Bm25(["Python et pandas", "Classification d'images", "Python"])
    scores = index.scores("python")
    assert scores[1] == 0
    assert scores[2] > scores[0] > 0  # shorter document, same term: higher BM25


def test_hybrid_search_finds_other_words_and_explains_the_rank() -> None:
    passages = cv_passages(PROFILE)
    embedder = FakeEmbedder()
    queries = ["Computer Vision"]
    hits = hybrid_search(
        queries, embedder.embed(queries), passages, embedder.embed([p.text for p in passages])
    )
    best = hits[0]
    assert best.text == "Classification d'images avec un CNN"
    assert best.bm25_rank is None  # no shared word: found by meaning only
    assert best.dense_rank == 1
    assert any("projets (pratique)" in reason for reason in best.reasons)
    assert 0 <= best.score <= 1


def test_semantic_layer_never_changes_the_deterministic_score() -> None:
    report = match(OFFER, PROFILE)
    before = report.model_dump()
    result = semantic_report(PROFILE, OFFER, report, FakeEmbedder())
    assert report.model_dump() == before
    status = {r.normalized: r.status for r in result.requirements}
    assert status["Python"] == "confirme"
    assert status["Computer Vision"] == "preuve_possible"  # images/CNN: to verify
    assert status["Angular"] == "aucune_preuve"
    assert result.counts == {"confirme": 1, "preuve_possible": 1, "aucune_preuve": 2}


def test_transferable_skills_keep_their_source() -> None:
    report = match(OFFER, PROFILE)
    result = semantic_report(PROFILE, OFFER, report, FakeEmbedder())
    k8s = next(r for r in result.requirements if r.normalized == "Kubernetes")
    sources = {(t.name, t.source) for t in k8s.transferable}
    assert ("Helm", "taxonomie") in sources  # same family in the taxonomy
    assert all("équivalent" in t.note or "vérifier" in t.note for t in k8s.transferable)


def test_esco_labels_become_aliases_only_when_unambiguous(monkeypatch: pytest.MonkeyPatch) -> None:
    fake: dict[str, Any] = {
        "concepts": {
            "Machine Learning": {
                "uri": "u1",
                "relation": "equivalent",
                "labels_fr": ["utiliser l'apprentissage automatique"],
            },
            "Deep Learning": {
                "uri": "u2",
                "relation": "equivalent",
                "labels_fr": ["réseaux", "apprentissage profond"],
            },
            "Cybersécurité": {"uri": "u3", "relation": "equivalent", "labels_fr": ["réseaux"]},
            "Git": {"uri": "u4", "relation": "broader", "labels_en": ["source control"]},
        }
    }
    monkeypatch.setattr(esco, "snapshot", lambda: fake)
    esco.esco_aliases.cache_clear()
    try:
        aliases = esco.esco_aliases()
        assert aliases["utiliser l'apprentissage automatique"] == "Machine Learning"
        assert "reseaux" not in aliases  # shared by two skills: ambiguous, dropped
        assert "source control" not in aliases  # broader concept: not a synonym
    finally:
        esco.esco_aliases.cache_clear()


def test_esco_relation_qualifiers_and_homonyms() -> None:
    git = {"label_en": "tools for software configuration management"}
    assert esco.relation("Git", git) == "broader"
    assert esco.relation("NLP", {"label_en": "natural language processing"}) == "equivalent"
    assert esco.relation("Machine Learning", {"label_fr": "ML (programmation informatique)"}) == (
        "equivalent"
    )
    assert esco.strip_qualifier("Python (programmation informatique)") == "Python"
    assert "Transformers" in esco.HOMONYMS and "Spark" in esco.HOMONYMS


def test_confirmed_evidence_comes_from_the_entry_the_matcher_cited() -> None:
    profile = PROFILE.model_copy(
        update={
            "education": [
                Entry(kind="education", title="Cycle ingénieur en informatique", evidence=["e"])
            ]
        }
    )
    report = match(OFFER, profile)
    result = semantic_report(profile, OFFER, report, FakeEmbedder())
    python = next(r for r in result.requirements if r.normalized == "Python")
    assert python.status == "confirme"
    assert python.best is not None and "Python" in python.best.text
    assert python.evidence  # the matcher's own evidence labels are kept


def test_bare_skill_names_and_unrelated_passages_are_not_evidence() -> None:
    report = match(OFFER, PROFILE)
    result = semantic_report(PROFILE, OFFER, report, FakeEmbedder())
    k8s = next(r for r in result.requirements if r.normalized == "Kubernetes")
    # 'Helm' is close by meaning, but a bare name of the skills list is not a proof.
    assert k8s.status == "aucune_preuve" and k8s.best is None
    assert all(t.source == "taxonomie" for t in k8s.transferable)
    names = [p for p in cv_passages(PROFILE) if not p.sentence]
    assert {"Helm", "Technologies : Python"} <= {p.text for p in names}


def _app(embedder: Any) -> tuple[Any, str, str]:
    app = create_app()
    app.state.embedder = embedder
    totals = {
        "sections": 0, "llm_sections": 0, "rules_sections": 0, "fallback_sections": 0,
        "llm_calls": 0, "cache_hits": 0, "provider_requests": 0, "prompt_tokens": 0,
        "completion_tokens": 0, "rejected_values": 0, "wall_ms": 0,
    }  # fmt: skip
    cv_id = app.state.analyses.put(
        LlmExtraction(
            model="t",
            prompt_version="t",
            status="completed",
            profile=PROFILE,
            sections=[],
            totals=totals,
        ),  # fmt: skip
        {},
    )
    offer_id = app.state.offers.put(
        OfferExtraction(
            model="t",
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
            },
        ),  # fmt: skip
        {},
    )
    return app, cv_id, offer_id


def test_semantic_api_and_live_search() -> None:
    app, cv_id, offer_id = _app(FakeEmbedder())
    with TestClient(app) as client:
        body = client.post("/api/v1/semantic", json={"cv_id": cv_id, "offer_id": offer_id}).json()
        assert body["model"] == "fake-embed"
        assert body["counts"]["preuve_possible"] == 1
        found = client.post(
            "/api/v1/semantic/search", json={"cv_id": cv_id, "query": "vision par ordinateur"}
        ).json()
        assert found["hits"][0]["text"] == "Classification d'images avec un CNN"
        assert "Computer Vision" in found["expanded"]  # taxonomy alias widened the query
        assert found["hits"][0]["relevance"] == "sens"
        nothing = client.post(
            "/api/v1/semantic/search", json={"cv_id": cv_id, "query": "comptabilité"}
        ).json()
        assert nothing["hits"] == []  # no relevant passage: said, not padded
        assert (
            client.post("/api/v1/semantic/search", json={"cv_id": "x", "query": "ab"}).status_code
            == 404
        )


def test_unavailable_embeddings_give_503() -> None:
    app, cv_id, offer_id = _app(DownEmbedder())
    with TestClient(app) as client:
        response = client.post("/api/v1/semantic", json={"cv_id": cv_id, "offer_id": offer_id})
        assert response.status_code == 503
        assert response.json()["detail"]["code"] == "embeddings_unreachable_or_timeout"


def test_project_that_uses_a_skill_outranks_the_bare_skills_list() -> None:
    """Regression (2026-12-08): the skills-list entry 'PyTorch' is rank 1 in BM25 and in
    dense, but the project that uses PyTorch must come first (practice + written words)."""
    from app.semantic.passages import Passage
    from app.semantic.retrieval import hybrid_search

    passages = [
        Passage("skills[0]", "compétences", "PyTorch", "PyTorch", ("p1-l9",), sentence=False),
        Passage(
            "projects[0]",
            "projets",
            "Vision",
            "Technologies : PyTorch, OpenCV",
            ("p1-l5",),
            sentence=False,
        ),
        Passage("education[0]", "formation", None, "Licence informatique", ("p1-l2",)),
    ]
    vectors = [[1.0, 0.0], [0.9, 0.3], [0.0, 1.0]]
    hits = hybrid_search(["PyTorch"], [[1.0, 0.0]], passages, vectors, top=None)
    assert [h.ref for h in hits][:2] == ["projects[0]", "skills[0]"]
    assert all(0 <= h.score <= 1 for h in hits)
    assert hits[0].score > hits[1].score  # no tie at a cap


def test_field_query_ranks_the_entry_that_uses_its_tools() -> None:
    """'Backend' is written nowhere; the project using FastAPI is ranked by the field's tools
    (ranking only: no lexical relevance is claimed)."""
    from app.semantic.engine import field_members
    from app.semantic.passages import Passage

    assert "FastAPI" in field_members("Backend")
    assert "PyTorch" in field_members("Machine Learning")  # sub-field Deep Learning
    assert field_members("Docker") == []
    passages = [
        Passage("education[0]", "formation", None, "Licence informatique", ("p1-l2",)),
        Passage("projects[0]", "projets", "API", "API de réservation avec FastAPI", ("p1-l5",)),
    ]
    vectors = [[0.0, 1.0], [0.0, 1.0]]  # no meaning signal: only the tools rank
    hits = hybrid_search(
        ["Backend"], [[1.0, 0.0]], passages, vectors, top=None, members=field_members("Backend")
    )
    assert hits[0].ref == "projects[0]"
    assert hits[0].relevance is None
    assert any("FastAPI" in reason for reason in hits[0].reasons)
