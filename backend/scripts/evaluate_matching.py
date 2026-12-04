"""Measure matching + recruiter review on synthetic CVs x synthetic offers.

Expectation fixed before running: each CV's natural offer must get its highest score
(ML CV -> AI offer, software -> backend, BI -> analyst, cloud -> DevOps, security -> SOC).
Also measured: review grounding (points kept / proposed, rejection reasons), tokens, latency.
Since recruiter-v3 the review receives the ATS v2 screen and the senior signals, as the API
does; the eligibility status and matcher/ATS disagreements are recorded per pair.

    python -m scripts.evaluate_matching --out ../experiments/match-eval-v1-4b.json
"""

import argparse
import json
import platform
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any

from app.ats.engine import evaluate_ats
from app.core.config import Settings
from app.documents.layout import inspect_layout
from app.documents.parser import parse_pdf
from app.extraction.extractor import extract_with_llm
from app.llm.routing import router_from_settings
from app.matching.matcher import match
from app.matching.recruiter import PROMPT_VERSION, review
from app.matching.senior import senior_signals
from app.matching.taxonomy import TAXONOMY_VERSION
from app.offers.extractor import extract_offer
from app.offers.sections import text_lines
from scripts.eval_corpus import load_specs, render

OFFERS = Path(__file__).resolve().parents[2] / "datasets" / "offer-eval-v1" / "offers.json"
EXPECTED = {
    "cv06-en-ml-subsections-current": "of01-fr-ia-sections",
    "cv03-en-software": "of02-en-backend-nice-to-have",
    "cv09-fr-bi-associatif": "of03-fr-analyst-inline-labels",
    "cv08-en-cloud-certs": "of04-fr-devops-paragraph",
    "cv10-en-security-minimal": "of08-fr-cyber-prerequis",
}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--no-review", action="store_true")
    args = parser.parse_args()
    settings = Settings()
    router = router_from_settings(settings)
    specs = {spec["id"]: spec for spec in load_specs()}
    offers_by_id = {o["id"]: o for o in json.loads(OFFERS.read_text(encoding="utf-8"))["offers"]}

    extractions = {}
    with tempfile.TemporaryDirectory() as folder:
        for cv_id in EXPECTED:
            pdf = Path(folder) / f"{cv_id}.pdf"
            render(specs[cv_id], pdf)
            document = parse_pdf(pdf.read_bytes())
            layout = inspect_layout(document)
            lines = [line for page in layout.pages for line in page.lines]
            extractions[cv_id] = (extract_with_llm(document, router), lines)
    cvs = {cv_id: extraction.profile for cv_id, (extraction, _) in extractions.items()}
    offers = {
        offer_id: extract_offer(text_lines(offers_by_id[offer_id]["text"]), router).profile
        for offer_id in EXPECTED.values()
    }

    pairs: list[dict[str, Any]] = []
    reasons: Counter[str] = Counter()
    kept = proposed = 0
    for cv_id, cv in cvs.items():
        for offer_id, offer in offers.items():
            report = match(offer, cv)
            extraction, lines = extractions[cv_id]
            ats = evaluate_ats(extraction, lines, offer)
            signals = senior_signals(cv, ats, report)
            pair: dict[str, Any] = {
                "cv": cv_id,
                "offer": offer_id,
                "score": report.score,
                "verdict": report.verdict,
                "mandatory": report.mandatory.model_dump(),
                "eligibility": ats.eligibility.status,
                "disagreements": signals.disagreements,
            }
            if not args.no_review:
                result, sheet = review(report, offer, cv, router, ats=ats, signals=signals)
                points = sum(
                    len(getattr(result, name))
                    for name in ("strengths", "gaps", "advice", "interview_questions")
                )
                rejected_points = [r for r in result.rejected if r.section != "summary"]
                kept += points
                proposed += points + len(rejected_points)
                reasons.update(r.reason for r in result.rejected)
                record = result.record
                pair |= {
                    "review_status": result.status,
                    "points_kept": points,
                    "points_rejected": len(rejected_points),
                    "summary_rejections": len(result.rejected) - len(rejected_points),
                    "fact_sheet_chars": len(sheet),
                    "prompt_tokens": record.prompt_tokens if record else 0,
                    "completion_tokens": record.completion_tokens if record else 0,
                    "latency_ms": record.latency_ms if record else 0,
                    "summary": result.summary,
                    "rejected": [r.model_dump() for r in result.rejected],
                }
            pairs.append(pair)
            label = f"{cv_id[:24]:<24} x {offer_id[:22]:<22}"
            print(f"{label} score={report.score:>3} {report.verdict}")

    top1 = {
        cv_id: max((p for p in pairs if p["cv"] == cv_id), key=lambda p: p["score"])["offer"]
        for cv_id in EXPECTED
    }
    correct = sum(top1[cv_id] == offer_id for cv_id, offer_id in EXPECTED.items())
    diagonal = [p["score"] for p in pairs if EXPECTED[p["cv"]] == p["offer"]]
    others = [p["score"] for p in pairs if EXPECTED[p["cv"]] != p["offer"]]
    reviewed = [p for p in pairs if "review_status" in p]
    summary: dict[str, Any] = {
        "top1_accuracy": f"{correct}/{len(EXPECTED)}",
        "top1": top1,
        "mean_score_expected_pair": round(sum(diagonal) / len(diagonal), 1),
        "mean_score_other_pairs": round(sum(others) / len(others), 1),
    }
    if reviewed:
        summary |= {
            "reviews_completed": sum(p["review_status"] == "completed" for p in reviewed),
            "reviews": len(reviewed),
            "points_kept_rate": round(kept / proposed, 3) if proposed else None,
            "rejection_reasons": dict(reasons),
            "prompt_tokens_mean": round(sum(p["prompt_tokens"] for p in reviewed) / len(reviewed)),
            "completion_tokens_mean": round(
                sum(p["completion_tokens"] for p in reviewed) / len(reviewed)
            ),
            "latency_ms_mean": round(sum(p["latency_ms"] for p in reviewed) / len(reviewed)),
        }
    report_json = {
        "taxonomy": TAXONOMY_VERSION,
        "prompt_version": PROMPT_VERSION,
        "model": settings.ollama_model,
        "python": platform.python_version(),
        "summary": summary,
        "pairs": pairs,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("x", encoding="utf-8") as handle:  # never overwrite a measurement
        json.dump(report_json, handle, ensure_ascii=False, indent=2)
    print(json.dumps(summary, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
