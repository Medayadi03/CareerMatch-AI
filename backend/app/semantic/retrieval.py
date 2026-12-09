"""Hybrid retrieval over the CV passages: BM25 + dense, RRF fusion, explained reranking.

1. BM25 ranks passages sharing words with the query (exact vocabulary). A query naming a
   field ('Backend') also ranks by the field's tools from the taxonomy ('FastAPI'...):
   `members`, used for ranking only (no lexical bonus, no relevance), written in
   `reasons` (added 2026-12-08);
2. dense ranks them by cosine of bge-m3 embeddings (same meaning, other words);
3. reciprocal rank fusion: rrf = 1/(60 + rank_bm25) + 1/(60 + rank_dense), the usual k=60;
4. deterministic reranking (the user's choice, no extra model), every bonus written in
   `reasons`:
   - base = rrf normalised by its maximum (rank 1 in both lists) -> [0, 1];
   - +0.10 if the passage is in an experience, project or association (practice beats a
     list), +0.05 if it is a certification;
   - +0.10 if the passage contains the query words as written (lexical confirmation);
   - final score divided by its maximum (1 + 0.10 + 0.10) -> [0, 1], never capped: a cap
     made a bare skills-list entry ('PyTorch', RRF 1.0 + lexical) tie with the project that
     uses it, so the practice bonus was lost (fixed 2026-12-08, measured by
     scripts/benchmark_quality.py --suite retrieval). It is RELATIVE: it orders, it never
     says a passage is relevant;
5. relevance, absolute and measured (scripts/calibrate_semantic.py):
   - "mots": every word of the query or of one of its synonyms is in the passage;
   - "sens": cosine >= SENSE_THRESHOLD on a written sentence. Lists of names (skills,
     technologies line, titles, certifications) are excluded: name-vs-name cosine is
     unreliable on bge-m3 (Azure/Docker 0.54 > PyTorch/TensorFlow 0.45);
   - otherwise None: shown nowhere as evidence.
Similarity is not mastery (AGENTS.md): a hit is a passage to read, not a proven skill.
"""

from collections.abc import Sequence
from typing import Literal

from app.semantic.bm25 import Bm25, tokens
from app.semantic.embeddings import cosine
from app.semantic.models import PassageHit
from app.semantic.passages import PRACTICE, Passage

RRF_K = 60
PRACTICE_BONUS = 0.10
CERTIFICATION_BONUS = 0.05
LEXICAL_BONUS = 0.10
MAX_SCORE = 1 + max(PRACTICE_BONUS, CERTIFICATION_BONUS) + LEXICAL_BONUS
# Measured on bge-m3 (scripts/calibrate_semantic.py): related sentences 0.42-0.65,
# unrelated 0.36-0.54 when bare names are included, <= 0.45 without them.
SENSE_THRESHOLD = 0.50


def _ranks(scores: Sequence[float], keep_zero: bool) -> list[int | None]:
    order = sorted(range(len(scores)), key=lambda i: -scores[i])
    ranks: list[int | None] = [None] * len(scores)
    rank = 0
    for index in order:
        if scores[index] <= 0 and not keep_zero:
            continue  # BM25 = 0: no shared word, no lexical rank
        rank += 1
        ranks[index] = rank
    return ranks


def hybrid_search(
    queries: list[str],
    query_vectors: list[list[float]],
    passages: list[Passage],
    passage_vectors: list[list[float]],
    top: int | None = 3,
    members: Sequence[str] = (),
) -> list[PassageHit]:
    """`queries`: the term and its other wordings (taxonomy, ESCO). Each passage keeps its
    best BM25 and best cosine over these wordings. `members`: tools of the field the query
    names, for BM25 ranking only."""
    if not passages:
        return []
    index = Bm25([p.text for p in passages])
    bm25 = [0.0] * len(passages)
    for query in queries:
        bm25 = [max(a, b) for a, b in zip(bm25, index.scores(query), strict=True)]
    via_member: list[str | None] = [None] * len(passages)
    for member in members:
        for i, value in enumerate(index.scores(member)):
            if value > bm25[i]:
                bm25[i], via_member[i] = value, member
    dense = [
        max(cosine(q, v) for q in query_vectors) if query_vectors else 0.0 for v in passage_vectors
    ]
    bm25_ranks = _ranks(bm25, keep_zero=False)
    dense_ranks = _ranks(dense, keep_zero=True)
    best_rrf = 2 / (RRF_K + 1)
    query_tokens = [set(tokens(q)) for q in queries]
    hits: list[PassageHit] = []
    for i, passage in enumerate(passages):
        dense_rank = dense_ranks[i] or len(passages)
        rrf = 1 / (RRF_K + dense_rank)
        if bm25_ranks[i] is not None:
            rrf += 1 / (RRF_K + bm25_ranks[i])  # type: ignore[operator]
        score = rrf / best_rrf
        reasons = [
            f"fusion RRF {rrf:.4f} (BM25 rang {bm25_ranks[i] or '—'}, dense rang {dense_rank})"
        ]
        if via_member[i]:
            reasons.append(f"outil du domaine écrit : {via_member[i]} (classement seulement)")
        if passage.section in PRACTICE:
            score += PRACTICE_BONUS
            reasons.append(f"+{PRACTICE_BONUS} passage dans {passage.section} (pratique)")
        elif passage.section == "certifications":
            score += CERTIFICATION_BONUS
            reasons.append(f"+{CERTIFICATION_BONUS} certification")
        words = set(tokens(passage.text))
        relevance: Literal["mots", "sens"] | None = None
        if any(q and q <= words for q in query_tokens):
            score += LEXICAL_BONUS
            reasons.append(f"+{LEXICAL_BONUS} mots de la requête écrits tels quels")
            relevance = "mots"
        elif dense[i] >= SENSE_THRESHOLD and passage.sentence:
            relevance = "sens"
            reasons.append(f"proche par le sens : cos {dense[i]:.3f} ≥ {SENSE_THRESHOLD}")
        hits.append(
            PassageHit(
                ref=passage.ref,
                section=passage.section,
                label=passage.label,
                text=passage.text,
                line_ids=list(passage.line_ids),
                bm25=round(bm25[i], 3),
                bm25_rank=bm25_ranks[i],
                dense=round(dense[i], 3),
                dense_rank=dense_rank,
                rrf=round(rrf, 5),
                score=round(score / MAX_SCORE, 3),
                relevance=relevance,
                reasons=reasons,
            )
        )
    hits.sort(key=lambda h: (-h.score, -h.dense))
    return hits if top is None else hits[:top]
