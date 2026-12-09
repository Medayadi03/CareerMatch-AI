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

from app.core.config import Settings
from app.extraction.grounding import norm
from app.llm.routing import router_from_settings
from app.matching.judging import judge_offer
from app.matching.skill_judge import SkillJudge
from app.matching.taxonomy import normalize_skill
from app.offers.extractor import extract_offer
from app.offers.models import OfferExtraction
from app.offers.sections import text_lines
from app.semantic.embeddings import OllamaEmbedder
from scripts.eval_metrics import Counts

CORPUS = Path(__file__).resolve().parents[2] / "datasets" / "offer-eval-v1" / "offers.json"
STRENGTHS = ("mandatory", "optional", "mentioned")
HEADER = ("title", "company", "location", "contract_type")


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
    return result


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--corpus", type=Path, default=CORPUS)
    parser.add_argument("--judge", action="store_true", help="apply the skill judge (bge-m3)")
    args = parser.parse_args()
    settings = Settings()
    router = router_from_settings(settings)
    judge = (
        SkillJudge(OllamaEmbedder(settings.ollama_url, settings.embedding_model, 120))
        if args.judge
        else None
    )
    judged_out: list[str] = []
    corpus = json.loads(args.corpus.read_text(encoding="utf-8"))
    totals = {s: Counts() for s in (*STRENGTHS, "any", "header", "constraints", "deliverables")}
    traps_total = traps_caught = education_ok = 0
    per_offer: list[dict[str, Any]] = []
    years_ok = 0
    for offer in corpus["offers"]:
        extraction = extract_offer(text_lines(offer["text"]), router)
        if judge is not None:
            removed = judge_offer(extraction.profile, judge) or []
            judged_out += [f"{offer['id']}: {r.term} ({r.score})" for r in removed]
        result = score(offer["gold"], extraction)
        for strength in STRENGTHS:
            totals[strength].add(result["strength"][strength])
        totals["any"].add(result["any"])
        totals["header"].add(result["header"])
        years_ok += result["years_ok"]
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
                "prompt_tokens": extraction.totals.prompt_tokens,
                "completion_tokens": extraction.totals.completion_tokens,
                "rejected_values": extraction.totals.rejected_values,
                "lexicon_additions": extraction.totals.lexicon_additions,
                "f1": {k: v.f1 for k, v in result["strength"].items()} | {"any": result["any"].f1},
                "errors": result["errors"],
            }
        )
        wall = extraction.totals.wall_ms
        print(f"{offer['id']:<34} any F1={result['any'].f1:.3f}  {wall:>8.0f} ms")
    count = len(per_offer)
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
    report = {
        "corpus": corpus["corpus"],
        "offer_count": count,
        "model": settings.ollama_model,
        "python": platform.python_version(),
        "summary": summary,
        "per_offer": per_offer,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("x", encoding="utf-8") as handle:  # never overwrite a measurement
        json.dump(report, handle, ensure_ascii=False, indent=2)
    print(json.dumps({k: v for k, v in summary.items()}, indent=1))


if __name__ == "__main__":
    main()
