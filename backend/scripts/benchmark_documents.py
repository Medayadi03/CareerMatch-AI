"""Development microbenchmark: python -m scripts.benchmark_documents --runs 20."""

import argparse
import hashlib
import json
import math
import platform
import subprocess
from dataclasses import dataclass
from pathlib import Path
from time import perf_counter

import pymupdf

from app.documents.parser import parse_pdf
from app.documents.pipeline import analyze_document


@dataclass(frozen=True)
class Case:
    name: str
    pages: tuple[str, ...]
    mentions: frozenset[str]
    passages: frozenset[tuple[str, str]]
    quality: str


CASES = (
    Case(
        "unrecognized_heading_and_technology",
        ("Selected work\nBuilt a Rust service and a Python client for an example project.",),
        frozenset({"Rust", "Python"}),
        frozenset(
            {("projects", "Built a Rust service and a Python client for an example project.")}
        ),
        "ready",
    ),
    Case(
        "fr",
        (
            "COMPETENCES\nPython, SQL\nEXPERIENCES\nStage backend dans une entreprise fictive\n"
            "FORMATION\nDiplome fictif en informatique\nPROJETS\nAPI FastAPI avec Docker",
        ),
        frozenset({"Python", "SQL", "FastAPI", "Docker"}),
        frozenset(
            {
                ("skills", "Python, SQL"),
                ("experience", "Stage backend dans une entreprise fictive"),
                ("education", "Diplome fictif en informatique"),
                ("projects", "API FastAPI avec Docker"),
            }
        ),
        "ready",
    ),
    Case(
        "en",
        (
            "Technical skills: JavaScript, C++, C#\nWork experience\n"
            "Example software internship\nEducation\nExample computer science degree\n"
            "Projects\nReact application",
        ),
        frozenset({"JavaScript", "C++", "C#", "React"}),
        frozenset(
            {
                ("skills", "JavaScript, C++, C#"),
                ("experience", "Example software internship"),
                ("education", "Example computer science degree"),
                ("projects", "React application"),
            }
        ),
        "ready",
    ),
    Case(
        "no_heading",
        ("J'ai construit une application Python pour un projet scolaire fictif.",),
        frozenset({"Python"}),
        frozenset(
            {
                (
                    "unclassified",
                    "J'ai construit une application Python pour un projet scolaire fictif.",
                )
            }
        ),
        "ready",
    ),
    Case(
        "negation",
        ("Skills\nJe ne connais pas Docker et je souhaite apprendre Python plus tard.",),
        frozenset({"Docker", "Python"}),
        frozenset(
            {("skills", "Je ne connais pas Docker et je souhaite apprendre Python plus tard.")}
        ),
        "ready",
    ),
    Case("empty", ("",), frozenset(), frozenset(), "unusable"),
    Case(
        "partial",
        ("Projects\nApplication FastAPI de demonstration avec tests et documentation.", ""),
        frozenset({"FastAPI"}),
        frozenset(
            {("projects", "Application FastAPI de demonstration avec tests et documentation.")}
        ),
        "review",
    ),
)


def create_pdf(case: Case) -> bytes:
    with pymupdf.open() as document:
        for text in case.pages:
            page = document.new_page()
            if text:
                page.insert_text((50, 50), text, fontsize=10)
        return bytes(document.tobytes())


def percentile(values: list[float], percent: float) -> float:
    if not values or not 0 < percent <= 100:
        raise ValueError("Non-empty samples and percentile in (0, 100] required")
    return sorted(values)[max(0, math.ceil(len(values) * percent / 100) - 1)]


def scores(tp: int, fp: int, fn: int) -> dict[str, float]:
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {"precision": precision, "recall": recall, "f1": f1}


def accumulate[T](predicted: set[T], expected: set[T], counts: list[int]) -> None:
    counts[0] += len(predicted & expected)
    counts[1] += len(predicted - expected)
    counts[2] += len(expected - predicted)


def run_benchmark(runs: int) -> dict[str, object]:
    if runs < 2:
        raise ValueError("At least two repetitions required")
    corpus = [(case, create_pdf(case)) for case in CASES]
    samples: dict[str, list[float]] = {"parse_ms": [], "analysis_ms": [], "total_ms": []}
    mention_counts = [0, 0, 0]
    passage_counts = [0, 0, 0]
    quality_correct = text_correct = evidence_valid = evidence_total = 0
    cases: list[dict[str, object]] = []
    for case, content in corpus:
        # One warmup per document. PDF generation and JSON output are outside timed intervals.
        analyzed = analyze_document(parse_pdf(content))
        for _ in range(runs):
            start = perf_counter()
            parsed = parse_pdf(content)
            after_parse = perf_counter()
            analyze_document(parsed)
            end = perf_counter()
            samples["parse_ms"].append((after_parse - start) * 1000)
            samples["analysis_ms"].append((end - after_parse) * 1000)
            samples["total_ms"].append((end - start) * 1000)
        quality_correct += analyzed.quality.status == case.quality
        text_correct += all(
            " ".join(page.text.split()) == " ".join(expected.split())
            for page, expected in zip(analyzed.document.pages, case.pages, strict=True)
        )
        profile = analyzed.structure
        mentions = {m.technology for m in profile.technology_mentions} if profile else set()
        passages: set[tuple[str, str]] = (
            {(p.section, p.evidence.quote) for p in profile.passages} if profile else set()
        )
        accumulate(mentions, set(case.mentions), mention_counts)
        accumulate(passages, set(case.passages), passage_counts)
        cases.append(
            {
                "case": case.name,
                "quality": analyzed.quality.status,
                "expected_quality": case.quality,
                "missed_technologies": sorted(set(case.mentions) - mentions),
                "unexpected_technologies": sorted(mentions - set(case.mentions)),
                "missed_section_passages": len(set(case.passages) - passages),
                "unexpected_section_passages": len(passages - set(case.passages)),
            }
        )
        if profile:
            sources = {(p.number, b.id): b.text for p in analyzed.document.pages for b in p.blocks}
            evidence = [p.evidence for p in profile.passages]
            evidence += [m.evidence for m in profile.technology_mentions]
            evidence += [m.context for m in profile.technology_mentions]
            for item in evidence:
                evidence_total += 1
                evidence_valid += (
                    sources[(item.page, item.block_id)][item.start : item.end] == item.quote
                )
    revision = subprocess.run(
        ["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=False
    )
    status = subprocess.run(
        ["git", "status", "--porcelain"], capture_output=True, text=True, check=False
    )
    return {
        "implementation_sha256": hashlib.sha256(
            b"".join(
                path.read_bytes()
                for path in sorted(
                    (Path(__file__).resolve().parents[1] / "app" / "documents").glob("*.py")
                )
            )
        ).hexdigest(),
        "corpus": "synthetic-development-v1",
        "case_results": cases,
        "documents": len(corpus),
        "corpus_source_sha256": hashlib.sha256(
            json.dumps(
                [
                    {
                        "name": case.name,
                        "pages": case.pages,
                        "mentions": sorted(case.mentions),
                        "passages": sorted(case.passages),
                        "quality": case.quality,
                    }
                    for case in CASES
                ],
                sort_keys=True,
                ensure_ascii=True,
            ).encode()
        ).hexdigest(),
        "python": platform.python_version(),
        "platform": platform.platform(),
        "pymupdf": pymupdf.VersionBind,
        "git_revision": revision.stdout.strip(),
        "working_tree_dirty": bool(status.stdout.strip()),
        "repetitions_per_document": runs,
        "warmups_per_document": 1,
        "samples_per_stage": len(corpus) * runs,
        "latency": {
            name: {"p50": percentile(values, 50), "p95": percentile(values, 95)}
            for name, values in samples.items()
        },
        "raw_latency_samples": samples,
        "mention_metrics_micro": scores(*mention_counts),
        "section_passage_metrics_micro": scores(*passage_counts),
        "quality_status_accuracy": quality_correct / len(corpus),
        "normalized_text_exact_document_accuracy": text_correct / len(corpus),
        "evidence_fidelity": evidence_valid / evidence_total if evidence_total else None,
        "limitations": [
            "development corpus, not independent evaluation",
            "no OCR or complex layouts",
            "warm timings exclude imports, file IO and JSON serialization",
            "mentions are not competence claims; section passages are not job entities",
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=int, default=20)
    args = parser.parse_args()
    if args.runs < 2:
        parser.error("--runs must be at least 2")
    print(json.dumps(run_benchmark(args.runs), indent=2))


if __name__ == "__main__":
    main()
