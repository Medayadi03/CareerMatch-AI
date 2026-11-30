"""Benchmark extraction configurations on the synthetic corpus: quality AND cost.

Usage (from backend/):
    python -m scripts.evaluate_extraction --configs rules,4b-static --out ../experiments/x.json

Each LLM configuration gets a fresh cache: the first pass is cold (real cost), the second
pass over the same CVs measures what the cache saves. Results are written once; an
existing output is never overwritten.
"""

import argparse
import hashlib
import json
import statistics
import sys
import urllib.request
from pathlib import Path
from time import perf_counter
from typing import Any

from app.core.config import Settings
from app.documents.parser import parse_pdf
from app.documents.profile import extract_profile
from app.documents.structured import extract_structure
from app.extraction.extractor import extract_with_llm
from app.extraction.prompts import PROMPT_VERSIONS, PromptStyle
from app.llm.gateway import gateway_from_settings
from app.llm.routing import CascadeRouter
from scripts.eval_corpus import CORPUS, build
from scripts.eval_metrics import CATEGORIES, Counts, from_llm, from_rules, overall, score

ROOT = Path(__file__).resolve().parents[2]
PRESETS: dict[str, tuple[list[str], PromptStyle]] = {
    "4b-per_task": (["qwen3:4b-instruct"], "per_task"),
    "4b-static": (["qwen3:4b-instruct"], "static"),
    "8b-static": (["qwen3:8b"], "static"),
    "coder7b-static": (["qwen2.5-coder:7b"], "static"),
    "cascade-4b-8b": (["qwen3:4b-instruct", "qwen3:8b"], "static"),
}


def router_for(models: list[str]) -> CascadeRouter:
    base = Settings()
    return CascadeRouter(
        [gateway_from_settings(base.model_copy(update={"ollama_model": m})) for m in models]
    )


def warm_up(model: str) -> dict[str, Any]:
    """Load the model once with a long timeout and report the load cost separately.

    Observed: a cold 7B load exceeded the 60 s per-call timeout, so every section call
    aborted the load and failed. Loading is a one-off cost, not a per-CV cost.
    """
    # An empty prompt makes Ollama load the model without generating anything; the same
    # num_ctx as the extraction calls avoids a second load at the first real call.
    payload = {"model": model, "keep_alive": "10m", "options": {"num_ctx": 4096}}
    request = urllib.request.Request(
        Settings().ollama_url + "/api/generate",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
    )
    started = perf_counter()
    try:
        with urllib.request.urlopen(request, timeout=600) as response:
            envelope = json.load(response)
    except OSError as error:
        return {"model": model, "status": f"load_failed:{type(error).__name__}"}
    return {
        "model": model,
        "status": "ok",
        "wall_ms": round((perf_counter() - started) * 1000, 1),
        "load_ms": round(envelope.get("load_duration", 0) / 1e6, 1),
    }


def percentile(values: list[float], q: float) -> float:
    ordered = sorted(values)
    return round(ordered[min(len(ordered) - 1, round(q * (len(ordered) - 1)))], 1)


def metadata() -> dict[str, Any]:
    code = sorted((ROOT / "backend" / "app").rglob("*.py"))
    digest = hashlib.sha256(b"".join(p.read_bytes() for p in code)).hexdigest()
    info: dict[str, Any] = {
        "corpus_sha256": hashlib.sha256(CORPUS.read_bytes()).hexdigest(),
        "implementation_sha256": digest,
        "prompt_versions": PROMPT_VERSIONS,
        "python": sys.version.split()[0],
    }
    try:
        with urllib.request.urlopen(Settings().ollama_url + "/api/tags", timeout=5) as r:
            info["models"] = {
                m["name"]: {"digest": m["digest"][:12], **m["details"]}
                for m in json.load(r)["models"]
            }
        with urllib.request.urlopen(Settings().ollama_url + "/api/version", timeout=5) as r:
            info["ollama_version"] = json.load(r)["version"]
    except OSError:
        info["models"] = "unavailable"
    return info


def evaluate(name: str, corpus: list[tuple[str, Path, dict[str, Any]]]) -> dict[str, Any]:
    totals = {category: Counts() for category in CATEGORIES}
    per_cv: list[dict[str, Any]] = []
    router = None if name == "rules" else router_for(PRESETS[name][0])
    style: PromptStyle = "static" if name == "rules" else PRESETS[name][1]
    loads = [warm_up(model) for model in PRESETS[name][0]] if router else []
    for load in loads:
        print(f"  {name:15} warm-up {load}")
    if any(load["status"] != "ok" for load in loads):
        return {
            "config": name,
            "models": PRESETS[name][0],
            "style": style,
            "warm_up": loads,
            "summary": None,
            "per_cv": [],
        }
    for cv_id, pdf, expected in corpus:
        document = parse_pdf(pdf.read_bytes())
        started = perf_counter()
        record: dict[str, Any] = {"id": cv_id}
        if router is None:
            prediction = from_rules(extract_profile(document, extract_structure(document)))
        else:
            result = extract_with_llm(document, router, prompt_style=style)
            prediction = from_llm(result.profile)
            record |= {
                "status": result.status,
                **result.totals.model_dump(
                    include={
                        "llm_calls",
                        "prompt_tokens",
                        "completion_tokens",
                        "prefill_ms",
                        "escalated_sections",
                        "fallback_sections",
                        "rejected_values",
                    }
                ),
            }
        record["wall_ms"] = round((perf_counter() - started) * 1000, 1)
        counts = score(expected, prediction)
        for category, value in counts.items():
            totals[category].add(value)
        record["f1"] = round(overall(counts).f1, 4)
        record["categories"] = {k: v.summary() for k, v in counts.items() if v.tp + v.fp + v.fn}
        per_cv.append(record)
        print(f"  {name:15} {cv_id:34} F1={record['f1']:.3f}  {record['wall_ms']:>9.0f} ms")

    walls = [r["wall_ms"] for r in per_cv]
    summary: dict[str, Any] = {
        "overall": overall(totals).summary(),
        "categories": {k: v.summary() for k, v in totals.items()},
        "wall_ms_per_cv": {"p50": percentile(walls, 0.5), "p95": percentile(walls, 0.95)},
    }
    if router is not None:
        for key in ("llm_calls", "prompt_tokens", "completion_tokens", "prefill_ms"):
            summary[f"{key}_per_cv"] = round(statistics.mean(r[key] for r in per_cv), 1)
        summary["escalated_sections"] = sum(r["escalated_sections"] for r in per_cv)
        summary["fallback_sections"] = sum(r["fallback_sections"] for r in per_cv)
        started = perf_counter()
        warm = [
            extract_with_llm(parse_pdf(pdf.read_bytes()), router, prompt_style=style).totals
            for _, pdf, _ in corpus
        ]
        summary["warm_pass"] = {
            "wall_ms_total": round((perf_counter() - started) * 1000, 1),
            "cache_hit_rate": round(
                sum(t.cache_hits for t in warm) / max(1, sum(t.llm_calls for t in warm)), 4
            ),
            "provider_requests": sum(t.provider_requests for t in warm),
        }
    return {
        "config": name,
        "models": PRESETS.get(name, ([], ""))[0],
        "style": style,
        "warm_up": loads,
        "summary": summary,
        "per_cv": per_cv,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--configs", default="rules,4b-static")
    parser.add_argument("--only", help="Comma-separated CV ids (default: whole corpus)")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.out.exists():
        parser.error(f"{args.out} exists; choose a new file (results are never overwritten)")
    names = args.configs.split(",")
    unknown = [n for n in names if n != "rules" and n not in PRESETS]
    if unknown:
        parser.error(f"unknown configs {unknown}; known: rules, {', '.join(PRESETS)}")
    corpus = build(ROOT / ".runtime" / "eval" / "cv-eval-v1")
    if args.only:
        wanted = set(args.only.split(","))
        corpus = [c for c in corpus if c[0] in wanted]
    runs: list[dict[str, Any]] = []
    report = {"corpus": "cv-eval-v1", "cv_count": len(corpus), "metadata": metadata(), "runs": runs}
    for name in names:
        runs.append(evaluate(name, corpus))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("x", encoding="utf-8") as handle:
        json.dump(report, handle, ensure_ascii=False, indent=2)
    print("\nconfig           F1     P      R      p50 ms   tokens/CV  calls/CV  escal.")
    for run in runs:
        s = run["summary"]
        if s is None:
            print(f"{run['config']:15} not measured: model could not be loaded")
            continue
        tokens = s.get("prompt_tokens_per_cv", 0) + s.get("completion_tokens_per_cv", 0)
        print(
            f"{run['config']:15} {s['overall']['f1']:.3f}  {s['overall']['precision']:.3f}  "
            f"{s['overall']['recall']:.3f}  {s['wall_ms_per_cv']['p50']:>8.0f}  "
            f"{tokens:>9.0f}  {s.get('llm_calls_per_cv', 0):>8}  "
            f"{s.get('escalated_sections', 0):>6}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
