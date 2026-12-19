"""Evaluation gate (ADR-057): the whole offer extraction pipeline, measured on every
synthetic corpus of datasets/eval-suite.json, compared with the recorded baseline.

    # CI (no model server): answers replayed from datasets/eval-cassettes/
    python -m scripts.eval_gate
    # locally, with Ollama, after a change of prompt, rule, agent or corpus:
    python -m scripts.eval_gate --record
    # accept the scores as the baseline (replayed answers are the real model's answers;
    # the diff of eval-suite.json is reviewed in the PR):
    python -m scripts.eval_gate --update-baseline

Fails (exit 1) when a metric drops below its baseline by more than the tolerance, when the
trap rate rises, or when an answer is missing from the cassettes (re-record locally).
After the measure, the learning agent (scripts/eval_learn.py) reads the errors of the
development corpora and writes its proposals; the held-out corpus is never learned from.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

from app.core.config import Settings
from app.llm.gateway import LlmGateway
from app.llm.providers import OllamaProvider
from app.llm.replay import ReplayMode, ReplayProvider
from app.llm.routing import CascadeRouter
from app.offers.nlp import warm_up
from scripts.eval_learn import learn
from scripts.eval_learn import markdown as learn_markdown
from scripts.evaluate_offers import evaluate

ROOT = Path(__file__).resolve().parents[2]
SUITE = ROOT / "datasets" / "eval-suite.json"
CASSETTES = ROOT / "datasets" / "eval-cassettes"
F1_METRICS = ("mandatory", "optional", "mentioned", "any", "header", "deliverables", "missions")


def metrics(summary: dict[str, Any]) -> dict[str, float]:
    """The gated numbers of a report: F1 of each field measured, and the trap rate."""
    values: dict[str, float] = {}
    for name in F1_METRICS:
        counts = summary.get(name)
        if isinstance(counts, dict) and counts["tp"] + counts["fp"] + counts["fn"] > 0:
            values[name] = float(counts["f1"])
    if "trap_rate" in summary:
        values["trap_rate"] = float(summary["trap_rate"])
    return values


def compare(baseline: dict[str, float], current: dict[str, float], tolerance: float) -> list[str]:
    """Regressions as readable lines; empty when the gate passes."""
    problems: list[str] = []
    for name, before in baseline.items():
        now = current.get(name)
        if now is None:
            problems.append(f"{name}: no longer measured (was {before})")
        elif name == "trap_rate":
            if now > before + tolerance:
                problems.append(f"trap_rate: {before} -> {now} (lower is better)")
        elif now < before - tolerance:
            problems.append(f"{name}: {before} -> {now}")
    return problems


def router_for(
    store: Path, mode: ReplayMode, settings: Settings
) -> tuple[CascadeRouter, ReplayProvider]:
    inner = (
        OllamaProvider(settings.ollama_url, settings.llm_request_timeout_seconds)
        if mode == "record"
        else None
    )
    provider = ReplayProvider(store, mode, inner)
    return CascadeRouter([LlmGateway(provider, settings.ollama_model)]), provider


def run(
    suite: dict[str, Any],
    mode: ReplayMode,
    settings: Settings,
    cassettes: Path = CASSETTES,
    root: Path = ROOT,
) -> dict[str, Any]:
    """Measure every corpus; returns {corpus: {report, misses, regressions}}."""
    results: dict[str, Any] = {}
    for entry in suite["corpora"]:
        name = entry["name"]
        corpus = json.loads((root / entry["path"]).read_text(encoding="utf-8"))
        router, provider = router_for(cassettes / f"{name}.json", mode, settings)
        report = evaluate(corpus, router, model=settings.ollama_model, quiet=True)
        if mode == "record":
            provider.save()
        current = metrics(report["summary"])
        failed = [o["id"] for o in report["per_offer"] if o["status"] == "unavailable"]
        regressions = compare(suite.get("baseline", {}).get(name, {}), current, suite["tolerance"])
        if provider.misses:
            regressions.append(f"{provider.misses} answers missing from the cassettes")
        if failed:
            regressions.append(f"model unavailable for {', '.join(failed)}")
        results[name] = {
            "role": entry["role"],
            "report": report,
            "metrics": current,
            "misses": provider.misses,
            "regressions": regressions,
        }
    return results


def table(suite: dict[str, Any], results: dict[str, Any]) -> str:
    lines = [
        "| Jeu | Rôle | Cas | Métriques (F1, taux de pièges) | Verdict |",
        "|---|---|---|---|---|",
    ]
    for name, result in results.items():
        before = suite.get("baseline", {}).get(name, {})
        cells = ", ".join(
            f"{k} {v:.3f}" + (f" (réf. {before[k]:.3f})" if k in before and before[k] != v else "")
            for k, v in result["metrics"].items()
        )
        verdict = "❌ " + "; ".join(result["regressions"]) if result["regressions"] else "✅"
        count = result["report"]["offer_count"]
        lines.append(f"| {name} | {result['role']} | {count} | {cells} | {verdict} |")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--record", action="store_true", help="call the local model and record")
    parser.add_argument("--update-baseline", action="store_true")
    parser.add_argument("--suite", type=Path, default=SUITE)
    parser.add_argument("--learn-out", type=Path, default=None, help="learning proposals (JSON)")
    args = parser.parse_args()
    settings = Settings()
    warm_up()  # spaCy loaded once, before the timed runs
    suite = json.loads(args.suite.read_text(encoding="utf-8"))
    results = run(suite, "record" if args.record else "replay", settings)

    corpora = {
        e["name"]: json.loads((ROOT / e["path"]).read_text(encoding="utf-8"))
        for e in suite["corpora"]
    }
    learning = learn(
        {name: r["report"] for name, r in results.items() if r["role"] == "dev"}, corpora
    )
    learning["holdout_errors"] = sum(
        bool(o["errors"])
        for r in results.values()
        if r["role"] == "holdout"
        for o in r["report"]["per_offer"]
    )
    report = "## Porte d'évaluation\n\n" + table(suite, results) + "\n\n" + learn_markdown(learning)
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    print(report)
    if summary_file := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(summary_file, "a", encoding="utf-8") as handle:
            handle.write(report + "\n")
    if args.learn_out:
        args.learn_out.parent.mkdir(parents=True, exist_ok=True)
        args.learn_out.write_text(
            json.dumps(learning, ensure_ascii=False, indent=1), encoding="utf-8"
        )

    if args.update_baseline:
        suite["baseline"] = {name: r["metrics"] for name, r in results.items()}
        args.suite.write_text(json.dumps(suite, ensure_ascii=False, indent=1) + "\n", "utf-8")
        print(f"baseline written to {args.suite}")
        return 0
    return 1 if any(r["regressions"] for r in results.values()) else 0


if __name__ == "__main__":
    sys.exit(main())
