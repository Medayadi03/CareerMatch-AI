"""Learning agent of the evaluation (ADR-057): every error of every subject is read and
turned into a proposal, never applied silently.

For each case of a development corpus (the held-out corpus is never read here):
- a skill found with the wrong strength            -> manual (strength rule, not a word list)
- a missed skill written in the text, unknown to the lexicons and written like a name
  (capital, digit or symbol)                         -> proposal: learn the skill
- a missed skill already known to the lexicons       -> manual (the pipeline lost it)
- a value extracted although it is a trap, or extracted, absent from every gold of the
  development corpora and unknown to the lexicons    -> proposal: learn "not a skill"
- missions, deliverables, constraints, header        -> manual, with the case id

    python -m scripts.eval_learn --proposals ../experiments/eval-learn.json --apply
    python -m scripts.eval_learn --proposals ... --apply --only "Burp Suite,OWASP"

`--apply` writes the accepted proposals to app/offers/learned_terms.json (reviewed in the
PR diff); its hash changes the extraction version and the cassettes must be re-recorded.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

from app.extraction.grounding import norm
from app.offers.learned import LEARNED_FILE, LearnedTerm, load
from app.offers.verification import is_known
from scripts.evaluate_offers import STRENGTHS, same

NAME_LIKE = re.compile(r"[A-Z0-9+#./]")  # 'Burp Suite', 'OWASP', 'C#', 'Node.js'
MAX_WORDS = 4


def _text(case: dict[str, Any]) -> str:
    if "text" in case:
        return str(case["text"])
    pages = case.get("pdf", {}).get("pages", [])
    return "\n".join(row[1] for page in pages for row in page)


def _line_with(term: str, text: str) -> str | None:
    pattern = re.compile(rf"(?<![\w.+#-]){re.escape(term)}(?![\w+#-])", re.IGNORECASE)
    return next((line.strip() for line in text.splitlines() if pattern.search(line)), None)


def _gold_names(case: dict[str, Any]) -> list[str]:
    return [n for s in STRENGTHS for n in case["gold"].get(s, [])]


def learn(reports: dict[str, dict[str, Any]], corpora: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Proposals and manual items from the errors of the development reports."""
    every_gold = [
        n for name in reports for case in corpora[name]["offers"] for n in _gold_names(case)
    ]
    rules = load()
    learned = {norm(t.term) for t in [*rules.skills, *rules.not_skills]}
    proposals: dict[tuple[str, str], dict[str, Any]] = {}
    manual: list[dict[str, Any]] = []

    def propose(action: str, term: str, origin: str, evidence: str | None, why: str) -> None:
        if norm(term) in learned:
            return
        key = (action, norm(term))
        if key in proposals:
            proposals[key]["seen_in"].append(origin)
            return
        proposals[key] = {
            "action": action, "term": term, "learned_from": origin, "seen_in": [origin],
            "evidence": evidence, "why": why,
        }  # fmt: skip

    for name, report in reports.items():
        cases = {c["id"]: c for c in corpora[name]["offers"]}
        for result in report["per_offer"]:
            errors = result["errors"]
            origin, text = f"{name}/{result['id']}", _text(cases[result["id"]])

            def note(field: str, detail: str, origin: str = origin) -> None:
                manual.append({"case": origin, "field": field, "detail": detail})

            missed = [(s, n) for s in STRENGTHS for n in errors.get(s, {}).get("missed", [])]
            extra = [(s, n) for s in STRENGTHS for n in errors.get(s, {}).get("extra", [])]
            for strength, term in list(missed):
                moved = next(((s, n) for s, n in extra if same(term, n)), None)
                if moved is not None:
                    missed.remove((strength, term))
                    extra.remove(moved)
                    note("strength", f"{term}: {moved[0]} au lieu de {strength}")
            for strength, term in missed:
                evidence = _line_with(term, text)
                if evidence is None:
                    note(strength, f"{term} attendu mais absent du texte tel quel (gold à revoir)")
                elif is_known(term):
                    note(strength, f"{term} est connu des lexiques mais a été perdu")
                elif NAME_LIKE.search(term) and len(term.split()) <= MAX_WORDS:
                    propose(
                        "add_skill", term, origin, evidence, "outil écrit comme un nom, inconnu"
                    )
                else:
                    note(
                        strength,
                        f"{term} manqué : mot courant, une règle est plus sûre qu'une liste",
                    )
            for trap in errors.get("traps", []):
                propose("add_not_skill", trap, origin, _line_with(trap, text), "piège annoté")
            for _, term in extra:
                if any(same(g, term) for g in every_gold):
                    note("extra", f"{term} ajouté ici, mais c'est une compétence ailleurs")
                elif is_known(term):
                    note("extra", f"{term} est une technologie connue : gold ou placement à revoir")
                else:
                    propose(
                        "add_not_skill", term, origin, _line_with(term, text),
                        "extrait, jamais attendu dans les jeux de développement",
                    )  # fmt: skip
            for field in ("missions", "deliverables", "constraints"):
                for value in errors.get(field, {}).get("missed", []):
                    note(field, f"manqué : {value}")
            for field in ("title", "company", "location", "contract_type"):
                if field in errors:
                    note(
                        field,
                        f"attendu {errors[field]['gold']!r}, obtenu {errors[field]['pred']!r}",
                    )
    return {"proposals": list(proposals.values()), "manual": manual}


def apply(proposals: list[dict[str, Any]], only: set[str] | None, path: Path = LEARNED_FILE) -> int:
    """Write the accepted proposals; returns how many were added."""
    rules = load(path)
    present = {norm(t.term) for t in [*rules.skills, *rules.not_skills]}
    added = 0
    for item in proposals:
        if only is not None and norm(item["term"]) not in only:
            continue
        if norm(item["term"]) in present:
            continue
        term = LearnedTerm(term=item["term"], learned_from=item["learned_from"])
        (rules.skills if item["action"] == "add_skill" else rules.not_skills).append(term)
        present.add(norm(item["term"]))
        added += 1
    rules.skills.sort(key=lambda t: norm(t.term))
    rules.not_skills.sort(key=lambda t: norm(t.term))
    path.write_text(
        json.dumps(rules.model_dump(mode="json"), ensure_ascii=False, indent=1) + "\n",
        encoding="utf-8",
    )
    return added


def markdown(learning: dict[str, Any]) -> str:
    lines = ["### Ce que l'agent d'évaluation a appris", ""]
    if learning["proposals"]:
        lines += ["| Proposition | Terme | Vu dans | Preuve |", "|---|---|---|---|"]
        for p in learning["proposals"]:
            label = "compétence à apprendre" if p["action"] == "add_skill" else "pas une compétence"
            lines.append(
                f"| {label} | {p['term']} | {', '.join(p['seen_in'])} | {p['evidence'] or '—'} |"
            )
    else:
        lines.append("Aucune règle sûre à proposer.")
    if learning["manual"]:
        lines += ["", f"À corriger à la main ({len(learning['manual'])}) :"]
        lines += [f"- {m['case']} · {m['field']} : {m['detail']}" for m in learning["manual"]]
    if "holdout_errors" in learning:
        lines += ["", f"Cas réservés avec erreurs (jamais appris) : {learning['holdout_errors']}"]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--proposals", type=Path, required=True, help="eval_gate --learn-out")
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--only", default="", help="comma-separated terms to accept")
    args = parser.parse_args()
    learning = json.loads(args.proposals.read_text(encoding="utf-8"))
    print(markdown(learning))
    if args.apply:
        only = {norm(t) for t in args.only.split(",") if t.strip()} or None
        print(f"{apply(learning['proposals'], only)} rule(s) added to {LEARNED_FILE.name}")


if __name__ == "__main__":
    main()
