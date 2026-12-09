"""Quality and speed benchmark of the skill pipeline (synthetic data only).

Three suites, each comparable run after run (results in experiments/):
  terms      is an extracted term a technology/field, or noise?  datasets/skill-eval-v1.
             Binary task "technology or domain" (positive) vs "noise"; soft skills,
             languages and contextual traps (a real tool misplaced in its offer) excluded.
             Metrics: precision, recall, F1 of the kept terms, noise rejection rate.
  retrieval  does the semantic search find the CV entry that proves a skill?
             Profiles built from datasets/cv-eval-v1 (no LLM), relevance labelled by
             construction: an entry is relevant to a query when it lists the technology.
             Query families: exact name, taxonomy alias, field of the technology.
             Rankers: BM25 alone, dense alone, RRF, production (RRF + reranking).
             Metrics on distinct entries: Recall@1, Recall@3, MRR, nDCG@5.
  latency    seconds per stage, p50/p95: cold, memory (L1), after a restart (Redis L2,
             disk L3 for public taxonomy names), LLM cache hit rate per pass.

    docker cp ... ; docker exec -e PYTHONPATH=/app careermatch-backend-1 \
        /app/.venv/bin/python /tmp/bq/scripts/benchmark_quality.py --data /tmp/bq/datasets
"""

import argparse
import json
import math
import tempfile
import time
from collections.abc import Callable
from functools import partial
from pathlib import Path
from statistics import median
from typing import Any

from app.cache import CacheBackends, backends_from_settings
from app.core.config import Settings
from app.extraction.models import CandidateProfile, Certification, Entry, IdentityProfile, Skill
from app.matching.matcher import match
from app.matching.skill_judge import (
    SkillJudge,
    embedding_text,
    features,
    load_weights,
    probability,
)
from app.matching.taxonomy import (
    ALIASES,
    DOMAINS,
    canonical,
    domain_of,
    is_known_name,
    lineage,
    requirement_kind,
)
from app.offers.models import OfferProfile, Requirement
from app.semantic.embeddings import OllamaEmbedder
from app.semantic.engine import expansions, field_members
from app.semantic.passages import cv_passages
from app.semantic.retrieval import hybrid_search

ROOT = Path(__file__).resolve().parents[2]
PRACTICE_KINDS = ("experience", "projects", "associations")

Judge = Callable[[str], bool]


# ---------------------------------------------------------------- terms
def rules_judge(term: str) -> bool:
    """Production today: a term is kept when the taxonomy rules call it a technology or
    a field (requirement_kind); 'unknown' and 'generic' are dropped."""
    return requirement_kind(term) in {"technology", "domain"}


def terms_suite(data: Path, judges: dict[str, Judge]) -> dict[str, Any]:
    terms: dict[str, Any] = json.loads(
        (data / "skill-eval-v1" / "terms.json").read_text(encoding="utf-8")
    )
    rows: list[dict[str, Any]] = [
        t
        for t in terms["terms"]
        if t["label"] in {"technology", "domain", "noise"} and not t["contextual"]
    ]
    results: dict[str, Any] = {}
    for name, judge in judges.items():
        tp = fp = fn = tn = 0
        errors: dict[str, list[str]] = {"bruit_garde": [], "competence_rejetee": []}
        started = time.perf_counter()
        for row in rows:
            kept, positive = judge(row["term"]), row["label"] != "noise"
            if kept and positive:
                tp += 1
            elif kept:
                fp += 1
                errors["bruit_garde"].append(row["term"])
            elif positive:
                fn += 1
                errors["competence_rejetee"].append(row["term"])
            else:
                tn += 1
        seconds = time.perf_counter() - started
        precision = tp / (tp + fp) if tp + fp else 1.0
        recall = tp / (tp + fn) if tp + fn else 1.0
        results[name] = {
            "n": len(rows), "tp": tp, "fp": fp, "fn": fn, "tn": tn,
            "precision": round(precision, 3), "recall": round(recall, 3),
            "f1": round(2 * precision * recall / (precision + recall), 3)
            if precision + recall else 0.0,
            "noise_rejected": round(tn / (tn + fp), 3) if tn + fp else 1.0,
            "ms_per_term": round(1000 * seconds / len(rows), 3),
            "errors": errors,
        }  # fmt: skip
    return results


# ---------------------------------------------------------------- profiles
def _items(section: dict[str, Any]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = section.get("items", [])
    return items + [i for sub in section.get("subsections", []) for i in sub["items"]]


def profile_from_spec(spec: dict[str, Any]) -> CandidateProfile:
    """A CandidateProfile built from the synthetic spec itself (the extraction is measured
    elsewhere): retrieval is judged on a perfect profile."""
    entries: dict[str, list[Entry]] = {k: [] for k in ("education", *PRACTICE_KINDS)}
    skills: list[Skill] = []
    certifications: list[Certification] = []
    presentation = spec["identity"].get("presentation")
    for section in spec["sections"]:
        kind = section["kind"]
        if kind == "summary":
            presentation = section["presentation"]
        elif kind in entries:
            for item in _items(section):
                entries[kind].append(
                    Entry(
                        kind=kind,
                        title=item.get("title"),
                        organization=item.get("organization"),
                        highlights=list(item.get("details", [])),
                        technologies=list(item.get("technologies", [])),
                        evidence=["s"],
                    )  # fmt: skip
                )
        elif kind == "skills":
            for group in section["groups"]:
                for item in group["items"]:
                    name = item if isinstance(item, str) else item["name"]
                    skills.append(Skill(name=name, category=group["category"], evidence=["s"]))
        elif kind == "certifications":
            certifications += [
                Certification(name=c["name"], evidence=["s"]) for c in _items(section)
            ]
    return CandidateProfile(
        document_sha256="0" * 64,
        identity=IdentityProfile(
            headline=spec["identity"].get("headline"), presentation=presentation
        ),
        skills=skills,
        certifications=certifications,
        **entries,
    )


def queries_for(profile: CandidateProfile) -> list[tuple[str, str, set[str]]]:
    """(family, query, relevant entry refs). Relevant = practice entries listing the tech."""
    owners: dict[str, set[str]] = {}
    for kind in PRACTICE_KINDS:
        for index, entry in enumerate(getattr(profile, kind)):
            for tech in entry.technologies:
                owners.setdefault(canonical(tech), set()).add(f"{kind}[{index}]")
    queries: list[tuple[str, str, set[str]]] = []
    aliases: dict[str, list[str]] = {}
    for alias, target in ALIASES.items():
        aliases.setdefault(target, []).append(alias)
    by_field: dict[str, set[str]] = {}
    for tech, refs in owners.items():
        queries.append(("nom", tech, refs))
        other = [a for a in sorted(aliases.get(tech, [])) if a.casefold() != tech.casefold()]
        if other:
            queries.append(("alias", other[0], refs))
        field = domain_of(tech)
        if field:
            for name in lineage(field)[:1]:
                by_field.setdefault(name, set()).update(refs)
    queries += [("domaine", field, refs) for field, refs in by_field.items()]
    return queries


# ---------------------------------------------------------------- retrieval
def _metrics(ranked: list[str], relevant: set[str]) -> dict[str, float]:
    distinct = list(dict.fromkeys(ranked))
    first = next((i + 1 for i, ref in enumerate(distinct) if ref in relevant), None)
    dcg = sum(1 / math.log2(i + 2) for i, ref in enumerate(distinct[:5]) if ref in relevant)
    ideal = sum(1 / math.log2(i + 2) for i in range(min(5, len(relevant))))
    return {
        "r1": float(first == 1), "r3": float(first is not None and first <= 3),
        "mrr": 1 / first if first else 0.0, "ndcg5": dcg / ideal if ideal else 0.0,
    }  # fmt: skip


def retrieval_suite(data: Path, embedder: OllamaEmbedder, members: bool = True) -> dict[str, Any]:
    specs = json.loads((data / "cv-eval-v1" / "cvs.json").read_text(encoding="utf-8"))["cvs"]
    rankers: dict[str, Callable[[Any], tuple[float, ...]]] = {
        "bm25": lambda h: (-(h.bm25 or 0),),
        "dense": lambda h: (-h.dense,),
        "rrf": lambda h: (-h.rrf,),
        "production": lambda h: (-h.score, -h.dense),
    }
    scores: dict[str, dict[str, list[dict[str, float]]]] = {}
    count = 0
    for spec in specs:
        profile = profile_from_spec(spec)
        passages = cv_passages(profile)
        vectors = embedder.embed([p.text for p in passages])
        for family, query, relevant in queries_for(profile):
            wordings = expansions(query)
            hits = hybrid_search(
                wordings,
                embedder.embed(wordings),
                passages,
                vectors,
                top=None,
                members=field_members(query) if members else (),
            )
            count += 1
            for ranker, key in rankers.items():
                ranked = [h.ref for h in sorted(hits, key=key)]
                for group in (family, "tout"):
                    scores.setdefault(ranker, {}).setdefault(group, []).append(
                        _metrics(ranked, relevant)
                    )
    summary: dict[str, Any] = {"queries": count}
    for ranker, groups in scores.items():
        summary[ranker] = {
            group: {
                "n": len(values),
                **{m: round(sum(v[m] for v in values) / len(values), 3) for m in values[0]},
            }
            for group, values in groups.items()
        }
    return summary


# ---------------------------------------------------------------- latency
def _stats(values: list[float]) -> dict[str, float]:
    ordered = sorted(values)
    p95 = ordered[min(len(ordered) - 1, math.ceil(0.95 * len(ordered)) - 1)]
    return {"n": len(values), "p50": round(median(values), 4), "p95": round(p95, 4)}


def _backends(settings: Settings, run: str, disk: Path | None = None) -> CacheBackends:
    """Real tiers with a run-specific Redis prefix: 'cold' is never served by a past run."""
    backends = backends_from_settings(
        settings.model_copy(update={"cache_disk_dir": str(disk) if disk else None})
    )
    if backends.redis is not None:
        backends.redis.prefix = f"cm:bench:{run}:"
    return backends


def _embedder(settings: Settings, backends: CacheBackends) -> OllamaEmbedder:
    """A fresh process as far as the cache is concerned: empty memory tier."""
    cache = backends.cache(f"emb:v1:{settings.embedding_model}", 4096, public_disk=True)
    return OllamaEmbedder(
        settings.ollama_url, settings.embedding_model, 120, cache=cache, public=is_known_name
    )


def _timed(action: Callable[[], object]) -> float:
    started = time.perf_counter()
    action()
    return time.perf_counter() - started


def _search(
    embedder: OllamaEmbedder, wordings: list[str], passages: list[Any], vectors: list[list[float]]
) -> None:
    """Same work as before the cache: the query embedding is inside the timing."""
    hybrid_search(wordings, embedder.embed(wordings), passages, vectors)


def latency_suite(data: Path, settings: Settings, offers: bool) -> dict[str, Any]:
    specs = json.loads((data / "cv-eval-v1" / "cvs.json").read_text(encoding="utf-8"))["cvs"]
    profiles = [profile_from_spec(s) for s in specs]
    run = str(time.time_ns())
    backends = _backends(settings, run)
    result: dict[str, Any] = {"tiers": backends.summary()["tiers"]}
    embedder = _embedder(settings, backends)
    embedder.embed([f"warm-up {run}"])  # load the model once: measure embedding, not loading
    texts_per_cv = [[p.text for p in cv_passages(profile)] for profile in profiles]
    cold = [_timed(partial(embedder.embed, texts)) for texts in texts_per_cv]
    warm = [_timed(partial(embedder.embed, texts)) for texts in texts_per_cv]
    result["embed_cv_cold_s"], result["embed_cv_memory_s"] = _stats(cold), _stats(warm)
    if backends.redis is not None:  # restart: memory lost, Redis kept
        restarted = _embedder(settings, _backends(settings, run))
        again = [_timed(partial(restarted.embed, texts)) for texts in texts_per_cv]
        result["embed_cv_after_restart_redis_s"] = _stats(again)
        result["embed_after_restart_hits"] = restarted.cache.stats.summary()
    with tempfile.TemporaryDirectory() as folder:  # public taxonomy names: disk tier
        names = sorted({n for family in DOMAINS.values() for n in family})
        first = _embedder(
            settings, _backends(settings.model_copy(update={"redis_url": None}), run, Path(folder))
        )
        result["embed_taxonomy_cold_s"] = round(_timed(partial(first.embed, names)), 4)
        later = _embedder(
            settings, _backends(settings.model_copy(update={"redis_url": None}), run, Path(folder))
        )
        result["embed_taxonomy_after_restart_disk_s"] = round(
            _timed(partial(later.embed, names)), 4
        )
        result["taxonomy_names"] = len(names)
        result["taxonomy_disk_hits"] = later.cache.stats.summary()
    offer = OfferProfile(
        requirements=[
            Requirement(
                name=n,
                category="technical",
                strength="mandatory",
                reason="bench",
                source=n,
                evidence=["o"],
            )  # fmt: skip
            for n in ("Python", "PyTorch", "Docker", "Kubernetes", "SQL", "FastAPI")
        ]
    )
    search, matching = [], []
    for profile in profiles:
        passages = cv_passages(profile)
        vectors = embedder.embed([p.text for p in passages])
        for query in ("Python", "Docker", "Deep Learning"):
            wordings = expansions(query)
            search.append(_timed(partial(_search, embedder, wordings, passages, vectors)))
        matching.append(_timed(partial(match, offer, profile)))
    result["search_query_s"], result["match_s"] = _stats(search), _stats(matching)
    if offers:
        result.update(_offer_latency(data, settings, run))
    return result


def _offer_latency(data: Path, settings: Settings, run: str) -> dict[str, Any]:
    from app.llm.routing import router_from_settings
    from app.offers.extractor import extract_offer
    from app.offers.sections import text_lines

    corpus = json.loads((data / "offer-eval-v2" / "offers.json").read_text(encoding="utf-8"))
    backends = _backends(settings, run)
    router = router_from_settings(settings, backends)
    passes = [("cold", router), ("memory", router)]
    if backends.redis is not None:  # restart: new process memory, same Redis
        passes.append(
            ("after_restart_redis", router_from_settings(settings, _backends(settings, run)))
        )
    result: dict[str, Any] = {}
    for label, current in passes:
        runs: list[float] = []
        hits = calls = 0
        for offer in corpus["offers"]:
            started = time.perf_counter()
            extraction = extract_offer(text_lines(offer["text"]), current)
            runs.append(time.perf_counter() - started)
            hits += extraction.totals.cache_hits
            calls += extraction.totals.llm_calls
        result[f"offer_extract_{label}_s"] = _stats(runs)
        result[f"llm_cache_hit_rate_{label}"] = round(hits / calls, 3) if calls else None
    return result


# ---------------------------------------------------------------- main
def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", type=Path, default=ROOT / "datasets")
    parser.add_argument("--suite", choices=["terms", "retrieval", "latency", "all"], default="all")
    parser.add_argument("--no-offers", action="store_true", help="skip LLM offer latency")
    parser.add_argument("--json", type=Path, default=None)
    parser.add_argument("--no-members", action="store_true", help="ablation: no field tools")
    args = parser.parse_args()
    settings = Settings()
    report: dict[str, Any] = {}
    if args.suite in {"terms", "all"}:
        judges: dict[str, Judge] = {"regles": rules_judge}
        weights = load_weights()
        if weights is not None:
            embedder = OllamaEmbedder(settings.ollama_url, settings.embedding_model, 120)
            judge = SkillJudge(embedder, weights)
            judges["juge"] = lambda term: judge.judge([term])[0].kept

            def alone(term: str) -> bool:  # the classifier without the known-name shortcut
                vector = embedder.embed([embedding_text(term)])[0]
                return probability(weights, features(term, vector)) >= weights.threshold

            judges["juge_seul"] = alone
        report["terms"] = terms_suite(args.data, judges)
    if args.suite in {"retrieval", "all"}:
        embedder = OllamaEmbedder(settings.ollama_url, settings.embedding_model, 120)
        report["retrieval"] = retrieval_suite(args.data, embedder, members=not args.no_members)
    if args.suite in {"latency", "all"}:
        report["latency"] = latency_suite(args.data, settings, offers=not args.no_offers)
    print(json.dumps(report, ensure_ascii=False, indent=1))
    if args.json:
        args.json.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
