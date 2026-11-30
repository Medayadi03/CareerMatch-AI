"""Live smoke test using a synthetic CV only; prints counts, never personal content."""

import json
from time import perf_counter

import httpx

from app.documents.pipeline import ResumeAnalysis
from scripts.create_profile_sample import build_sample


def main() -> int:
    started = perf_counter()
    with httpx.Client(timeout=200) as client:
        response = client.post(
            "http://127.0.0.1:8000/api/v1/documents/analyze",
            params={"mode": "hybrid"},
            files={"file": ("synthetic.pdf", build_sample(), "application/pdf")},
        )
    if response.status_code != 200:
        print(json.dumps({"http_status": response.status_code}))
        return 1
    result = ResumeAnalysis.model_validate_json(response.content)
    report = result.hybrid
    assert report is not None
    print(
        json.dumps(
            {
                "status": report.status,
                "model": report.model,
                "ner_entities": len(report.entities),
                "sections": len(report.sections),
                "accepted_facts": sum(len(s.facts) for s in report.sections),
                "rejected_facts": report.rejected_fact_count,
                "warnings": report.warnings,
                "wall_seconds": round(perf_counter() - started, 3),
                "scope": "synthetic_smoke_test_not_accuracy_benchmark",
            }
        )
    )
    return 0 if report.status == "review_required" and report.sections else 1


if __name__ == "__main__":
    raise SystemExit(main())
