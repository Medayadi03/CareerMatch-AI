"""Add one subject or offer to an evaluation corpus (ADR-057), so the pipeline learns from it.

    python -m scripts.eval_add_case --corpus ../datasets/subject-eval-v1/offers.json \\
        --id sv09-nouveau-sujet --text-file sujet.txt

The current extraction (local model) pre-fills the gold, marked `"reviewed": false`: an
unreviewed case is never scored. A human corrects the gold, sets `"reviewed": true`, then
records again (`eval_gate --record`). Only synthetic or anonymised texts: a text with an
e-mail address or a phone number is refused, nothing is sent outside the machine.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

from app.core.config import Settings
from app.llm.routing import CascadeRouter, router_from_settings
from app.offers.extractor import extract_offer
from app.offers.sections import text_lines

EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
PHONE = re.compile(r"(?:\+\d{1,3}[\s.-]?)?(?:\d[\s.-]?){8,}")
CASE_ID = re.compile(r"^[a-z0-9][a-z0-9-]{2,60}$")


def personal_data(text: str) -> list[str]:
    found = []
    if EMAIL.search(text):
        found.append("adresse e-mail")
    if PHONE.search(text):
        found.append("numéro de téléphone")
    return found


def draft_case(case_id: str, text: str, router: CascadeRouter) -> dict[str, Any]:
    extraction = extract_offer(text_lines(text), router)
    profile = extraction.profile
    by = {
        s: [r.normalized or r.name for r in profile.requirements if r.strength == s]
        for s in ("mandatory", "optional", "mentioned")
    }
    return {
        "id": case_id,
        "reviewed": False,
        "text": text,
        "gold": {
            "title": profile.title,
            "company": profile.company,
            "location": profile.location,
            "contract_type": profile.contract_type,
            "experience_years_min": profile.experience_years_min,
            **by,
            "missions": list(profile.responsibilities),
        },
    }


def add(corpus_path: Path, case: dict[str, Any]) -> None:
    corpus = json.loads(corpus_path.read_text(encoding="utf-8"))
    if any(o["id"] == case["id"] for o in corpus["offers"]):
        raise SystemExit(f"{case['id']} existe déjà dans {corpus_path.name}")
    corpus["offers"].append(case)
    corpus_path.write_text(json.dumps(corpus, ensure_ascii=False, indent=1) + "\n", "utf-8")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--corpus", type=Path, required=True)
    parser.add_argument("--id", required=True)
    parser.add_argument("--text-file", type=Path, required=True)
    args = parser.parse_args()
    if not CASE_ID.match(args.id):
        parser.error("id : minuscules, chiffres et tirets (ex. sv09-nouveau-sujet)")
    text = args.text_file.read_text(encoding="utf-8").strip()
    if problems := personal_data(text):
        raise SystemExit("Refusé : " + ", ".join(problems) + ". Anonymisez le texte d'abord.")
    add(args.corpus, draft_case(args.id, text, router_from_settings(Settings())))
    print(f"{args.id} ajouté (non relu) : corrigez son gold puis mettez reviewed à true.")


if __name__ == "__main__":
    main()
