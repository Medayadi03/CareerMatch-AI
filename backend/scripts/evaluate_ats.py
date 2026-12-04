"""Validate the ATS engine against annotated cases (datasets/ats-eval-v1). 0 LLM token.

Each case gives a CV result (as /cv/extract returns it), an offer and gold labels:
lexical / normalized presence of every offer term, the eligibility status and the real
language errors. The script prints the agreement and EVERY disagreement, so a human can
decide whether the engine or the annotation is wrong.

    python -m scripts.evaluate_ats
    python -m scripts.evaluate_ats --cases my-annotations.json --out ../experiments/x.json
"""

import argparse
import json
from pathlib import Path
from typing import Any

from app.ats.engine import evaluate_ats
from app.extraction.models import (
    CandidateProfile,
    DateRange,
    Entry,
    IdentityProfile,
    Language,
    LlmExtraction,
    Skill,
)
from app.offers.entities import normalized_name
from app.offers.models import OfferProfile, Requirement
from app.offers.sections import text_lines
from scripts.eval_metrics import Counts

CASES = Path(__file__).resolve().parents[2] / "datasets" / "ats-eval-v1" / "cases.json"
TOTALS = {
    "sections": 0, "llm_sections": 0, "rules_sections": 0, "fallback_sections": 0,
    "llm_calls": 0, "cache_hits": 0, "provider_requests": 0, "prompt_tokens": 0,
    "completion_tokens": 0, "rejected_values": 0, "wall_ms": 0,
}  # fmt: skip


def _entry(kind: str, spec: dict[str, Any]) -> Entry:
    dates = None
    if spec.get("start"):
        dates = DateRange(raw=f"{spec['start']} - {spec.get('end', '')}", **{
            "start": spec["start"], "end": spec.get("end")
        })  # fmt: skip
    return Entry(
        kind=kind,
        title=spec.get("title"),
        organization=spec.get("organization"),
        description=spec.get("description"),
        highlights=spec.get("highlights", []),
        technologies=spec.get("technologies", []),
        dates=dates,
        evidence=["c-l1"],
    )


def build_extraction(cv: dict[str, Any]) -> LlmExtraction:
    profile = CandidateProfile(
        document_sha256="0" * 64,
        identity=IdentityProfile(email="x@example.com", phone="+216 00 000 000"),
        education=[_entry("education", e) for e in cv.get("education", [])],
        experience=[_entry("experience", e) for e in cv.get("experience", [])],
        projects=[_entry("projects", e) for e in cv.get("projects", [])],
        skills=[Skill(name=name, evidence=["c-l1"]) for name in cv.get("skills", [])],
        languages=[Language(evidence=["c-l1"], **lang) for lang in cv.get("languages", [])],
    )
    return LlmExtraction(
        model="annotated",
        prompt_version="gold",
        status="completed",
        profile=profile,
        sections=[],
        totals=TOTALS,
    )


def build_offer(spec: dict[str, Any]) -> OfferProfile:
    requirements = [
        Requirement(
            name=r["name"],
            normalized=normalized_name(r["name"]),
            category=r["category"],
            strength=r["strength"],
            level=r.get("level"),
            reason="gold",
            source=r["name"],
            evidence=["o-l1"],
        )
        for r in spec.get("requirements", [])
    ]
    return OfferProfile(
        education=spec.get("education"),
        experience=spec.get("experience"),
        experience_years_min=spec.get("experience_years_min"),
        constraints=spec.get("constraints", []),
        requirements=requirements,
    )


def _count(counts: Counts, gold: bool, predicted: bool) -> None:
    counts.tp += gold and predicted
    counts.fp += predicted and not gold
    counts.fn += gold and not predicted


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--cases", type=Path, default=CASES)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    corpus = json.loads(args.cases.read_text(encoding="utf-8"))
    lexical, normalized, spelling = Counts(), Counts(), Counts()
    agree = {"lexical": 0, "normalized": 0, "eligibility": 0}
    terms = 0
    disagreements: list[dict[str, Any]] = []
    for case in corpus["cases"]:
        lines = text_lines(case["cv"]["text"])
        report = evaluate_ats(build_extraction(case["cv"]), lines, build_offer(case["offer"]))
        gold = case["gold"]
        hits = {k.term: k for k in report.keywords or []}
        for term, expected in gold["keywords"].items():
            hit = hits[term]
            terms += 1
            for name, counts, value in (
                ("lexical", lexical, hit.lexical.found),
                ("normalized", normalized, hit.normalized_match.found),
            ):
                _count(counts, expected[name], value)
                if expected[name] == value:
                    agree[name] += 1
                else:
                    disagreements.append(
                        {
                            "case": case["id"],
                            "term": term,
                            "indicator": name,
                            "gold": expected[name],
                            "engine": value,
                        }  # fmt: skip
                    )
        if report.eligibility.status == gold["eligibility"]:
            agree["eligibility"] += 1
        else:
            disagreements.append(
                {
                    "case": case["id"],
                    "indicator": "eligibility",
                    "gold": gold["eligibility"],
                    "engine": report.eligibility.status,
                    "reason": report.eligibility.reason,
                }  # fmt: skip
            )
        flagged = {i.word.casefold() for i in report.language_issues}
        expected_errors = {w.casefold() for w in gold["language_errors"]}
        spelling.tp += len(flagged & expected_errors)
        spelling.fp += len(flagged - expected_errors)
        spelling.fn += len(expected_errors - flagged)
        if flagged != expected_errors:
            disagreements.append(
                {
                    "case": case["id"],
                    "indicator": "language_errors",
                    "missed": sorted(expected_errors - flagged),
                    "extra": sorted(flagged - expected_errors),
                }  # fmt: skip
            )
    count = len(corpus["cases"])
    summary = {
        "annotator": corpus.get("annotator"),
        "cases": count,
        "terms": terms,
        "lexical_accuracy": round(agree["lexical"] / terms, 4),
        "normalized_accuracy": round(agree["normalized"] / terms, 4),
        "normalized": normalized.summary(),
        "eligibility_accuracy": round(agree["eligibility"] / count, 4),
        "language_errors": spelling.summary(),
    }
    print(json.dumps(summary, ensure_ascii=False, indent=1))
    for item in disagreements:
        print("DÉSACCORD", json.dumps(item, ensure_ascii=False))
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with args.out.open("x", encoding="utf-8") as handle:  # never overwrite a measurement
            json.dump(
                {"corpus": corpus["corpus"], "summary": summary, "disagreements": disagreements},
                handle,
                ensure_ascii=False,
                indent=2,
            )


if __name__ == "__main__":
    main()
