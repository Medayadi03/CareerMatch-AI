"""Semantic matching contracts (3.2). Every score is shown with its components."""

from typing import Literal

from pydantic import BaseModel, Field


class PassageHit(BaseModel):
    """One passage of the CV found for a query, with how it was ranked."""

    ref: str = Field(description="Item of the CV result: 'experience[0]', 'skills[3]'")
    section: str
    label: str | None = None
    text: str
    line_ids: list[str] = Field(default_factory=list)
    bm25: float = Field(description="Okapi BM25 score (lexical)")
    bm25_rank: int | None = Field(default=None, description="1 = best; None = no shared word")
    dense: float = Field(description="Cosine similarity of the embeddings (semantic)")
    dense_rank: int
    rrf: float = Field(description="Reciprocal rank fusion of both ranks (k = 60)")
    score: float = Field(
        ge=0, le=1, description="Relative rank score (best of the list = 1): orders, never proves"
    )
    relevance: Literal["mots", "sens"] | None = Field(
        default=None,
        description="mots: every word of the query (or of a synonym) is in the passage; sens: "
        "cosine >= the measured threshold on a written sentence; None: not relevant",
    )
    reasons: list[str] = Field(description="Why this rank: every bonus is written here")


class EscoLink(BaseModel):
    uri: str
    label: str | None = None
    relation: Literal["equivalent", "broader"] = Field(
        description="equivalent: same skill; broader: a wider ESCO concept (context only)"
    )


class TransferableSkill(BaseModel):
    name: str
    source: Literal["taxonomie"]
    note: str


class RequirementSemantic(BaseModel):
    term: str
    normalized: str
    strength: str
    esco: EscoLink | None = None
    matcher_status: str = Field(description="Deterministic matcher status (unchanged)")
    status: Literal["confirme", "preuve_possible", "aucune_preuve"] = Field(
        description="confirme: the deterministic matcher already found it; preuve_possible: "
        "a passage is semantically close, to verify (similarity is not mastery); "
        "aucune_preuve: nothing close in the CV"
    )
    evidence: list[str] = Field(
        default_factory=list, description="Labels of the deterministic matcher's evidence"
    )
    best: PassageHit | None = None
    hits: list[PassageHit] = Field(default_factory=list)
    transferable: list[TransferableSkill] = Field(default_factory=list)


class SemanticReport(BaseModel):
    model: str
    passages: int
    requirements: list[RequirementSemantic]
    counts: dict[str, int]
    thresholds: dict[str, float]
    elapsed_ms: int
    limits: list[str]


class SearchResult(BaseModel):
    query: str
    expanded: list[str] = Field(description="Query + taxonomy and ESCO labels actually searched")
    model: str
    hits: list[PassageHit]
    elapsed_ms: int
