"""Semantic matching CV <-> offer (3.2): a layer ON TOP of the deterministic matcher.

For every technical requirement of the offer:
- ESCO: the concept is shown (equivalent or broader); only an EQUIVALENT concept's
  labels, without their qualifiers, widen the query;
- hybrid retrieval (BM25 + bge-m3, RRF, explained reranking) ranks the CV passages;
- status:
  confirme        the deterministic matcher already found it; the passage shown is taken
                  from the CV entries the matcher cited, never from the raw top-1;
  preuve_possible the matcher found nothing, but a passage is relevant ("mots": the words
                  of a synonym are written; "sens": cosine >= measured threshold on a
                  sentence). Shown "à vérifier", never counted (similarity is not mastery);
  aucune_preuve   no relevant passage;
- transferable skills: only the taxonomy substitutes the matcher used. Name-vs-name
  embedding similarity was measured unreliable (Machine Learning/Kubernetes 0.72 >
  MLflow/DVC 0.37) and is not used.
The deterministic score and verdict are NOT changed: no double counting, no unexplained
points. Thresholds: scripts/calibrate_semantic.py, docs/SEMANTIC_MATCHING.md.
"""

from time import perf_counter

from app.extraction.grounding import norm
from app.extraction.models import CandidateProfile
from app.matching.esco import esco_entry, esco_labels
from app.matching.models import MatchReport, RequirementMatch
from app.matching.taxonomy import (
    DOMAINS,
    canonical,
    concept_domain,
    lineage,
    normalize_skill,
    spellings,
)
from app.offers.models import OfferProfile
from app.semantic.embeddings import Embedder
from app.semantic.models import (
    EscoLink,
    PassageHit,
    RequirementSemantic,
    SearchResult,
    SemanticReport,
    TransferableSkill,
)
from app.semantic.passages import cv_passages
from app.semantic.retrieval import SENSE_THRESHOLD, hybrid_search

FOUND = {"used", "via_domain", "listed", "certified", "learning"}
LIMITS = [
    "Une preuve possible est un passage pertinent par les mots ou par le sens : à relire, ce "
    "n'est pas une compétence prouvée (similarité ≠ maîtrise).",
    "Le score de correspondance reste celui du matching déterministe : la couche sémantique "
    "ne lui ajoute aucun point.",
    f"Seuil de sens (cos ≥ {SENSE_THRESHOLD}) mesuré sur un petit jeu synthétique ; ESCO n'est "
    "relié qu'aux compétences de la taxonomie (correspondances exactes, homonymes exclus).",
]


def expansions(name: str) -> list[str]:
    """The term, its taxonomy spellings and the labels of its equivalent ESCO concept."""
    value = canonical(normalize_skill(name))
    found = [name, value, *esco_labels(value)]
    found += [s for s in spellings(value) if len(s) > 2]
    unique: dict[str, str] = {}
    for item in found:
        unique.setdefault(norm(item), item)
    return list(unique.values())[:8]


def field_members(name: str) -> list[str]:
    """Tools of the field a query names ('Backend' -> FastAPI, Django...), sub-fields
    included ('Machine Learning' -> also Deep Learning, NLP...). Empty for a tool."""
    value = canonical(normalize_skill(name))
    field = concept_domain(value) or (value if value in DOMAINS else None)
    if field is None:
        return []
    fields = [d for d in DOMAINS if field in lineage(d)]
    members = dict.fromkeys(m for d in fields for m in DOMAINS[d] if norm(m) != norm(value))
    return list(members)


def _evidence_passage(matched: RequirementMatch, hits: list[PassageHit]) -> PassageHit | None:
    """Best passage among the CV entries the deterministic matcher cited: the one that
    writes the term first, then the best ranked."""
    refs = {"{}[{}]".format(*e.ref.rsplit(".", 1)) for e in matched.evidence if "." in e.ref}
    cited = [h for h in hits if h.ref in refs]
    return min(cited, key=lambda h: (h.relevance != "mots", -h.score), default=None)


def semantic_report(
    profile: CandidateProfile, offer: OfferProfile, report: MatchReport, embedder: Embedder
) -> SemanticReport:
    start = perf_counter()
    passages = cv_passages(profile)
    passage_vectors = embedder.embed([p.text for p in passages]) if passages else []
    by_name = {norm(item.name): item for item in report.requirements}
    results: list[RequirementSemantic] = []
    for requirement in offer.requirements:
        if requirement.category in {"soft_skill", "language"}:
            continue
        matched = by_name.get(norm(requirement.name))
        if matched is None:
            continue
        queries = expansions(requirement.name)
        ranked = hybrid_search(
            queries,
            embedder.embed(queries),
            passages,
            passage_vectors,
            top=None,
            members=field_members(requirement.name),
        )
        relevant = [h for h in ranked if h.relevance is not None]
        if matched.status in FOUND:
            status, best = "confirme", _evidence_passage(matched, ranked)
        elif relevant:
            status, best = "preuve_possible", relevant[0]
        else:
            status, best = "aucune_preuve", None
        transferable = [
            TransferableSkill(
                name=name,
                source="taxonomie",
                note="même famille d'outils (taxonomie) : transférable, pas équivalent",
            )  # fmt: skip
            for name in (matched.via if matched.status == "transferable" else [])
        ]
        entry = esco_entry(matched.canonical)
        esco = (
            EscoLink(uri=entry["uri"], label=entry.get("label_fr"), relation=entry["relation"])
            if entry
            else None
        )
        results.append(
            RequirementSemantic(
                term=requirement.name,
                normalized=matched.canonical,
                strength=requirement.strength,
                esco=esco,
                matcher_status=matched.status,
                status=status,
                evidence=[e.label for e in matched.evidence],
                best=best,
                hits=relevant[:3],
                transferable=transferable,
            )
        )
    counts = {
        s: sum(r.status == s for r in results)
        for s in ("confirme", "preuve_possible", "aucune_preuve")
    }
    return SemanticReport(
        model=embedder.model,
        passages=len(passages),
        requirements=results,
        counts=counts,
        thresholds={"sens": SENSE_THRESHOLD},
        elapsed_ms=round((perf_counter() - start) * 1000),
        limits=LIMITS,
    )


def search_cv(profile: CandidateProfile, query: str, embedder: Embedder) -> SearchResult:
    """Free search in the CV ('vision par ordinateur', 'travail en équipe'...)."""
    start = perf_counter()
    passages = cv_passages(profile)
    queries = expansions(query)
    ranked = hybrid_search(
        queries,
        embedder.embed(queries),
        passages,
        embedder.embed([p.text for p in passages]) if passages else [],
        top=None,
        members=field_members(query),
    )
    # Only relevant passages: an empty list means "nothing about it in the CV".
    hits = [h for h in ranked if h.relevance is not None][:5]
    return SearchResult(
        query=query,
        expanded=queries,
        model=embedder.model,
        hits=hits,
        elapsed_ms=round((perf_counter() - start) * 1000),
    )
