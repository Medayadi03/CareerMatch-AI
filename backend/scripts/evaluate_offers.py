"""Measure offer extraction on the synthetic corpus datasets/offer-eval-v1.

Scores (micro P/R/F1 over the corpus):
- per strength: a requirement counts only if found with the right strength;
- any strength: was the skill found at all (separates recall from classification);
- header: title, company, location, contract, minimum years.
A predicted name matches a gold name when, normalized, one contains the other as whole
words ('réseaux TCP/IP' ~ 'TCP/IP'), one-to-one.

    python -m scripts.evaluate_offers --out ../experiments/offer-eval-v1-4b.json
"""

import argparse
import json
import platform
import re
from pathlib import Path
from typing import Any

import pymupdf

from app.core.config import Settings
from app.documents.layout import LayoutLine, inspect_layout
from app.documents.parser import parse_pdf
from app.extraction.grounding import norm
from app.llm.routing import CascadeRouter, router_from_settings
from app.matching.judging import judge_offer
from app.matching.skill_judge import SkillJudge
from app.matching.taxonomy import normalize_skill
from app.offers.extractor import extract_offer
from app.offers.models import OfferExtraction
from app.offers.sections import text_lines
from app.semantic.embeddings import OllamaEmbedder
from scripts.eval_metrics import Counts


def pdf_lines(spec: dict[str, Any]) -> list[LayoutLine]:
    """A synthetic offer rendered as a real PDF (PyMuPDF), then parsed like an upload:
    {"header": str, "footer": bool, "pages": [[[x, text, size, bold], ...], ...]}."""
    with pymupdf.open() as document:
        pages = spec["pages"]
        for number, rows in enumerate(pages, start=1):
            page, y = document.new_page(), 50.0
            if spec.get("header"):
                page.insert_text((50, 30), spec["header"], fontsize=8, fontname="helv")
            for x, text, size, bold in rows:
                page.insert_text((x, y), text, fontsize=size, fontname="hebo" if bold else "helv")
                y += size + 4
            if spec.get("footer"):
                page.insert_text((280, 820), f"Page {number}/{len(pages)}", fontsize=8)
        content = document.tobytes()
    layout = inspect_layout(parse_pdf(content))
    return [line for page in layout.pages for line in page.lines if line.text.strip()]


CORPUS = Path(__file__).resolve().parents[2] / "datasets" / "offer-eval-v1" / "offers.json"
STRENGTHS = ("mandatory", "optional", "mentioned")
HEADER = ("title", "company", "location", "contract_type")
# subject-eval-v1 (fiches de sujets PFE) adds 'missions': responsibilities found, as written.


def same(gold: str, pred: str) -> bool:
    if norm(normalize_skill(gold)) == norm(normalize_skill(pred)):
        return True  # 'JS' ~ 'JavaScript', 'English' ~ 'anglais'
    a, b = norm(gold), norm(pred)
    if not a or not b:
        return False

    def inside(part: str, whole: str) -> bool:
        return bool(re.search(rf"(?<!\w){re.escape(part)}(?!\w)", whole))

    return a == b or inside(a, b) or inside(b, a)


def match(gold: list[str], pred: list[str]) -> tuple[Counts, list[str], list[str]]:
    """One-to-one matching; returns counts, missed gold names, extra predicted names."""
    remaining = list(pred)
    missed: list[str] = []
    for name in gold:
        hit = next((p for p in remaining if same(name, p)), None)
        if hit is None:
            missed.append(name)
        else:
            remaining.remove(hit)
    tp = len(gold) - len(missed)
    return Counts(tp=tp, fp=len(remaining), fn=len(missed)), missed, remaining


def score(gold: dict[str, Any], extraction: OfferExtraction) -> dict[str, Any]:
    profile = extraction.profile
    predicted = {
        s: [r.normalized or r.name for r in profile.requirements if r.strength == s]
        for s in STRENGTHS
    }
    result: dict[str, Any] = {"strength": {}, "errors": {}}
    for strength in STRENGTHS:
        counts, missed, extra = match(gold[strength], predicted[strength])
        result["strength"][strength] = counts
        if missed or extra:
            result["errors"][strength] = {"missed": missed, "extra": extra}
    every_gold = [n for s in STRENGTHS for n in gold[s]]
    names = [r.normalized or r.name for r in profile.requirements]
    result["any"], _, _ = match(every_gold, names)
    if "traps" in gold:  # offer-eval-v2: what must NOT become a requirement
        # Judged on the names the result shows (normalized): 'pipeline RAG' shown as 'RAG'.
        caught = [t for t in gold["traps"] if any(norm(t) == norm(n) for n in names)]
        result["traps"] = {"total": len(gold["traps"]), "extracted": caught}
        result["constraints"], missed_c, extra_c = match(gold["constraints"], profile.constraints)
        result["deliverables"], missed_d, extra_d = match(
            gold["deliverables"], profile.deliverables
        )
        result["education_ok"] = gold["education"] == (profile.education is not None)
        for key, missed, extra in (
            ("constraints", missed_c, extra_c),
            ("deliverables", missed_d, extra_d),
        ):
            if missed or extra:
                result["errors"][key] = {"missed": missed, "extra": extra}
        if caught:
            result["errors"]["traps"] = caught
    header = Counts()
    for field in HEADER:
        if field not in gold:
            continue
        expected, value = gold[field], getattr(profile, field)
        if expected and value and same(expected, value):
            header.tp += 1
        else:
            header.fn += expected is not None
            header.fp += value is not None
            result["errors"][field] = {"gold": expected, "pred": value}
    years_ok = gold.get("experience_years_min") == profile.experience_years_min
    if not years_ok:
        result["errors"]["experience_years_min"] = {
            "gold": gold.get("experience_years_min"),
            "pred": profile.experience_years_min,
        }
    result["header"], result["years_ok"] = header, years_ok
    if "missions" in gold:  # subject-eval-v1: is the description placed as missions?
        missions = Counts()
        found = list(profile.responsibilities)
        for mission in gold["missions"]:
            hit = next(
                (m for m in found if norm(mission) in norm(m) or norm(m) in norm(mission)), None
            )
            if hit is None:
                missions.fn += 1
                result["errors"].setdefault("missions", {"missed": []})["missed"].append(mission)
            else:
                missions.tp += 1
                found.remove(hit)
        missions.fp = len(found)
        result["missions"] = missions
    return result


def evaluate(
    corpus: dict[str, Any],
    router: CascadeRouter,
    *,
    model: str,
    roles: bool = True,
    reader: bool = True,
    review: bool = True,
    judge: SkillJudge | None = None,
    quiet: bool = False,
) -> dict[str, Any]:
    """Run the shared extraction on every reviewed case of a corpus and score it. A case
    marked `"reviewed": false` (draft gold, see scripts/eval_add_case.py) is skipped."""
    judged_out: list[str] = []
    totals = {
        s: Counts()
        for s in (*STRENGTHS, "any", "header", "constraints", "deliverables", "missions")
    }
    traps_total = traps_caught = education_ok = 0
    per_offer: list[dict[str, Any]] = []
    years_ok = 0
    cases = [o for o in corpus["offers"] if o.get("reviewed", True)]
    for offer in cases:
        lines = pdf_lines(offer["pdf"]) if "pdf" in offer else text_lines(offer["text"])
        extraction = extract_offer(lines, router, roles=roles, reader=reader, review=review)
        if judge is not None:
            removed = judge_offer(extraction.profile, judge) or []
            judged_out += [f"{offer['id']}: {r.term} ({r.score})" for r in removed]
        result = score(offer["gold"], extraction)
        for strength in STRENGTHS:
            totals[strength].add(result["strength"][strength])
        totals["any"].add(result["any"])
        totals["header"].add(result["header"])
        years_ok += result["years_ok"]
        if "missions" in result:
            totals["missions"].add(result["missions"])
        if "traps" in result:
            traps_total += result["traps"]["total"]
            traps_caught += len(result["traps"]["extracted"])
            education_ok += result["education_ok"]
            totals["constraints"].add(result["constraints"])
            totals["deliverables"].add(result["deliverables"])
        per_offer.append(
            {
                "id": offer["id"],
                "status": extraction.status,
                "wall_ms": extraction.totals.wall_ms,
                "llm_calls": extraction.totals.llm_calls,
                "section_roles": extraction.section_roles,
                "prompt_tokens": extraction.totals.prompt_tokens,
                "completion_tokens": extraction.totals.completion_tokens,
                "rejected_values": extraction.totals.rejected_values,
                "lexicon_additions": extraction.totals.lexicon_additions,
                "f1": {k: v.f1 for k, v in result["strength"].items()} | {"any": result["any"].f1},
                "errors": result["errors"],
            }
        )
        if not quiet:
            wall = extraction.totals.wall_ms
            print(f"{offer['id']:<34} any F1={result['any'].f1:.3f}  {wall:>8.0f} ms")
    count = max(len(per_offer), 1)
    summary: dict[str, Any] = {name: counts.summary() for name, counts in totals.items()}
    summary["years_accuracy"] = round(years_ok / count, 4)
    if traps_total:
        summary["trap_rate"] = round(traps_caught / traps_total, 4)  # lower is better
        summary["traps_extracted"] = traps_caught
        summary["traps_total"] = traps_total
        summary["education_presence_accuracy"] = round(education_ok / count, 4)
    summary["wall_ms_mean"] = round(sum(o["wall_ms"] for o in per_offer) / count, 1)
    summary["prompt_tokens_mean"] = round(sum(o["prompt_tokens"] for o in per_offer) / count, 1)
    summary["completion_tokens_mean"] = round(
        sum(o["completion_tokens"] for o in per_offer) / count, 1
    )
    if judge is not None:
        summary["judged_out"] = judged_out
    return {
        "corpus": corpus["corpus"],
        "offer_count": len(per_offer),
        "skipped_unreviewed": len(corpus["offers"]) - len(cases),
        "model": model,
        "section_roles": roles,
        "document_reader": reader,
        "review_agent": review,
        "python": platform.python_version(),
        "summary": summary,
        "per_offer": per_offer,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--corpus", type=Path, default=CORPUS)
    parser.add_argument("--judge", action="store_true", help="apply the skill judge (bge-m3)")
    parser.add_argument(
        "--no-roles", action="store_true", help="vocabulary only: no section-role agent"
    )
    parser.add_argument(
        "--no-reader", action="store_true", help="lines as given: no 4-step document reader"
    )
    parser.add_argument("--no-review", action="store_true", help="no review agent")
    args = parser.parse_args()
    settings = Settings()
    judge = (
        SkillJudge(OllamaEmbedder(settings.ollama_url, settings.embedding_model, 120))
        if args.judge
        else None
    )
    report = evaluate(
        json.loads(args.corpus.read_text(encoding="utf-8")),
        router_from_settings(settings),
        model=settings.ollama_model,
        roles=not args.no_roles,
        reader=not args.no_reader,
        review=not args.no_review,
        judge=judge,
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("x", encoding="utf-8") as handle:  # never overwrite a measurement
        json.dump(report, handle, ensure_ascii=False, indent=2)
    print(json.dumps(report["summary"], indent=1))


if __name__ == "__main__":
    main()
