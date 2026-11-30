"""Explicit live Ollama acceptance probes using only synthetic documents."""

import argparse
import json
from pathlib import Path
from time import perf_counter

import httpx

from app.core.config import Settings
from app.documents.hybrid_models import HybridReport
from app.documents.parser import parse_pdf
from app.documents.pipeline import analyze_document
from scripts.validate_extraction import Probe, create_pdf


def semantic_checks(name: str, report: HybridReport) -> dict[str, bool]:
    facts = [(s.section, f.field, f.value, f.assertion) for s in report.sections for f in s.facts]
    checks = {"available": report.status == "review_required" and bool(facts)}
    if name == "intent":
        for value, assertion in (("Python", "negated"), ("Docker", "desired")):
            matches = [f for f in facts if f[1] in {"technology", "skill"} and f[2] == value]
            checks[value] = bool(matches) and all(f[3] == assertion for f in matches)
    elif name == "identity":
        names = [f[2] for f in facts if f[0] == "identity" and f[1] == "full_name"]
        checks["candidate_not_referee"] = names == ["Alex Exemple"]
    elif name == "grouping":
        sections = [
            entry for s in report.sections if s.section == "projects" for entry in s.entries
        ]
        checks["two_projects"] = len(sections) == 2
        for title, technology in (("Atlas", "Python"), ("Boreal", "React")):
            matching_sections = [
                s for s in sections if any(f.field == "title" and f.value == title for f in s.facts)
            ]
            checks[title] = len(matching_sections) == 1 and {
                f.value for f in matching_sections[0].facts if f.field in {"technology", "skill"}
            } == {technology}
    else:
        raise ValueError("Unknown semantic probe")
    return checks


CASES = (
    ("intent", "Projects\nAtlas\nJe ne maitrise pas Python. Je souhaite apprendre Docker."),
    (
        "identity",
        "Nom : Alex Exemple\nProfil\nEtudiant en informatique.\n"
        "References\nNom : Camille Temoin\nResponsable du stage fictif.",
    ),
    (
        "grouping",
        "Projet : Atlas\nDescription : API realisee avec Python.\n"
        "Projet : Boreal\nDescription : Interface realisee avec React.",
    ),
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--model", choices=["qwen3:4b", "qwen3:4b-instruct", "qwen3:8b"], default="qwen3:4b"
    )
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Output already exists")
    settings = Settings(ollama_model=args.model, ollama_url="http://127.0.0.1:11434")
    metadata: dict[str, object] = {}
    try:
        with httpx.Client(timeout=10, trust_env=False) as client:
            version = client.get(settings.ollama_url + "/api/version")
            version.raise_for_status()
            tags = client.get(settings.ollama_url + "/api/tags")
            tags.raise_for_status()
            metadata = {
                "ollama": version.json(),
                "model": next(
                    (m for m in tags.json()["models"] if m["name"] == settings.ollama_model), None
                ),
            }
    except (httpx.HTTPError, ValueError, KeyError):
        metadata = {"metadata_unavailable": True}
    results: list[dict[str, object]] = []
    for name, text in CASES:
        start = perf_counter()
        result = analyze_document(
            parse_pdf(create_pdf(Probe(name, (text,), {}))), hybrid_settings=settings
        )
        assert result.hybrid is not None
        checks = semantic_checks(name, result.hybrid)
        results.append(
            {
                "case": name,
                "checks": checks,
                "passed": all(checks.values()),
                "wall_seconds": round(perf_counter() - start, 3),
                "report": result.hybrid.model_dump(),
            }
        )
        print(json.dumps({"case": name, "checks": checks}), flush=True)
    passed = all(r["passed"] for r in results)
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(
            {
                "corpus": "synthetic-semantic-probes-v1",
                "metadata": metadata,
                "all_passed": passed,
                "results": results,
                "limitations": [
                    "Three targeted cases, not a representative benchmark",
                    "Only named fields and relations are annotated",
                    "One execution per case; no token or hardware benchmark",
                ],
            },
            stream,
            ensure_ascii=False,
            indent=2,
        )
        stream.write("\n")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
