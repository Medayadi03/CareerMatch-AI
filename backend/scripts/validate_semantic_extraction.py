"""Live synthetic acceptance probes for revisable hierarchy and consolidated profiles."""

import argparse
import hashlib
import json
from pathlib import Path
from time import perf_counter

import httpx
import pymupdf

from app.core.config import Settings
from app.documents.parser import parse_pdf
from app.documents.pipeline import analyze_document


def sample(two_columns: bool) -> bytes:
    with pymupdf.open() as pdf:
        page = pdf.new_page()
        if two_columns:
            page.insert_text(
                (310, 50),
                "Projects\nProjet : Atlas\nDescription : API Python\n"
                "Projet : Boreal\nDescription : Interface React",
                fontsize=10,
            )
            page.insert_text((50, 50), "Skills\nSQL\nDocker", fontsize=10)
        else:
            page.insert_text(
                (50, 50),
                "Skills\nPython\nEngineering portfolio\nAtlas\n"
                "Description : API Rust\nTechnologies : Rust",
                fontsize=10,
            )
        return bytes(pdf.tobytes())


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--model",
        default="qwen3:4b-instruct",
        choices=["qwen3:4b-instruct", "qwen3:4b", "qwen3:8b"],
    )
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("Output must not exist")
    settings = Settings(ollama_model=args.model, ollama_url="http://127.0.0.1:11434")
    with httpx.Client(timeout=10, trust_env=False) as client:
        tags = client.get(settings.ollama_url + "/api/tags")
        tags.raise_for_status()
        version = client.get(settings.ollama_url + "/api/version")
        version.raise_for_status()
        metadata = {
            "ollama": version.json(),
            "model": next((m for m in tags.json()["models"] if m["name"] == args.model), None),
        }
    cases: list[dict[str, object]] = []
    for columns in (False, True):
        start = perf_counter()
        result = analyze_document(parse_pdf(sample(columns)), hybrid_settings=settings)
        assert (
            result.profile is not None
            and result.hybrid is not None
            and result.structure is not None
        )
        projects = result.profile.projects
        expected_titles = ["Atlas", "Boreal"] if columns else ["Atlas"]
        expected_tech = [{"Python"}, {"React"}] if columns else [{"Rust"}]
        checks = {
            "llm_available": result.hybrid.status == "review_required",
            "regions_proposed": bool(result.hybrid.proposed_regions),
            "project_titles": [p.title.value if p.title else None for p in projects]
            == expected_titles,
            "technology_ownership": [set(t.value for t in p.technologies) for p in projects]
            == expected_tech,
            "one_projects_section": len(
                [s for s in result.structure.sections if s.section == "projects"]
            )
            == 1,
            "columns": result.structure.layout.pages[0].columns == (2 if columns else 1),
        }
        if not columns:
            checks["revision_accepted"] = any(
                d.kind == "region"
                and d.status == "accepted"
                and d.proposed == "projects"
                and "skills" in d.baseline
                for d in result.hybrid.decisions
            )
        case: dict[str, object] = {
            "case": "two_columns" if columns else "unknown_heading",
            "checks": checks,
            "passed": all(checks.values()),
            "wall_seconds": round(perf_counter() - start, 3),
            "analysis": result.model_dump(),
        }
        cases.append(case)
        print(json.dumps({"case": case["case"], "checks": checks}), flush=True)
    root = Path(__file__).resolve().parents[1]
    report = {
        "corpus": "semantic-revision-development-v1",
        "metadata": metadata,
        "implementation_sha256": hashlib.sha256(
            b"".join(p.read_bytes() for p in sorted((root / "app/documents").glob("*.py")))
        ).hexdigest(),
        "all_passed": all(c["passed"] for c in cases),
        "cases": cases,
        "limitations": [
            "Two synthetic development cases, not an independent benchmark",
            "Single executions, no controlled cold/warm latency comparison",
        ],
    }
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(report, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    return 0 if report["all_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
