"""Build datasets/skill-eval-v1/terms.json: is an extracted term a skill, or noise?

Synthetic, no personal data. Sources, each term tagged with its provenance:
- offer-eval-v1/v2 gold requirements (positives) and traps (negatives); a trap that is a
  real tool misplaced in its offer (Slack in the perks) is a technology, flagged
  `contextual`: a term-level judge cannot see the context, the extractor must;
- cv-eval-v1 skills and entry technologies (positives);
- curated cases reported by the user on 2026-12-07 (description nouns of a project card,
  OCR garbage of a blurred capture) and recent tools outside the taxonomy.
Labels: technology | domain | soft_skill | language | noise. The binary task scored by the
benchmark is "technology or domain" vs "noise"; soft skills and languages are kept for
other measures, contextual traps are excluded from the binary task.

    cd backend && python -m scripts.build_skill_eval
"""

import json
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2] / "datasets"
OUT = ROOT / "skill-eval-v1" / "terms.json"

SOFT = {
    "travail en equipe", "travail en équipe", "autonomie", "communication", "communication skills",
    "curiosité", "esprit d'analyse", "rigueur", "sens de l'analyse",
}  # fmt: skip
LANGUAGES = {"english", "anglais", "arabe", "français"}
DOMAINS = {
    "computer vision", "cybersécurité", "deep learning", "machine learning", "nlp",
    "statistics", "réseaux", "pentest", "unit tests", "llm", "rag",
}  # fmt: skip
# Traps of the offer corpus that ARE tools, misplaced in their offer (perks, company).
CONTEXTUAL = {"AWS", "GitHub Copilot", "JetBrains", "MacBook Pro", "SAP", "Salesforce", "Slack"}

CURATED: list[tuple[str, str, str]] = [
    # (term, label, why) — user report 2026-12-07, project card '#AI-PROJECT'
    ("catalogue de services", "noise", "nom de la description d'une fiche projet"),
    ("trame de réponse", "noise", "nom de la description d'une fiche projet"),
    ("liste de questions", "noise", "nom de la description d'une fiche projet"),
    ("commercial", "noise", "adjectif de la description"),
    ("coplote", "noise", "lecture OCR de « copilote »"),
    ("Copilote IA", "noise", "titre du projet, pas une compétence"),
    ("Plateforme Web", "noise", "pied de fiche"),
    ("appels d'offres", "noise", "objet métier de la description"),
    ("équipe commerciale", "noise", "objet métier de la description"),
    ("propositions commerciales", "noise", "titre du projet"),
    ("Durée 6 mois", "noise", "pied de fiche"),
    ("Profils 2 stagiaires", "noise", "pied de fiche"),
    # OCR garbage observed on the blurred benchmark cards (scripts/benchmark_ocr.py)
    ("Gcirert", "noise", "bruit OCR (Qdrant flou)"),
    ("Ftd)", "noise", "bruit OCR (FastAPI flou)"),
    ("LangGieech", "noise", "bruit OCR (LangGraph flou)"),
    ("Techeob pies", "noise", "bruit OCR (Technologies flou)"),
    ("Pistedoree Veh", "noise", "bruit OCR (Plateforme Web flou)"),
    ("Moca»", "noise", "bruit OCR (Node.js flou)"),
    # generic or empty words seen in offers
    ("Engineering", "noise", "terme générique"),
    ("Software", "noise", "terme générique"),
    ("solution innovante", "noise", "formule d'annonce"),
    ("besoins métier", "noise", "formule d'annonce"),
    ("environnement dynamique", "noise", "formule d'annonce"),
    ("bonne humeur", "noise", "formule d'annonce"),
    ("projet ambitieux", "noise", "formule d'annonce"),
    ("Bac+5", "noise", "diplôme, pas une compétence"),
    # recent tools outside the taxonomy (should be recognised as technologies)
    ("n8n", "technology", "outil d'automatisation"),
    ("Make", "technology", "outil d'automatisation"),
    ("Zapier", "technology", "outil d'automatisation"),
    ("LangGraph", "technology", "framework d'agents LLM"),
    ("Qdrant", "technology", "base vectorielle"),
    ("LlamaIndex", "technology", "framework RAG"),
    ("Pinecone", "technology", "base vectorielle"),
    ("Weaviate", "technology", "base vectorielle"),
    ("Ollama", "technology", "serveur de modèles local"),
    ("vLLM", "technology", "serveur d'inférence"),
    ("Supabase", "technology", "backend as a service"),
    ("DuckDB", "technology", "base analytique"),
    ("Polars", "technology", "bibliothèque de données"),
    ("Dagster", "technology", "orchestrateur de données"),
    ("ArgoCD", "technology", "déploiement continu"),
    ("Keycloak", "technology", "gestion d'identité"),
    ("LLM Evaluation", "domain", "évaluation de modèles de langage"),
    ("prompt engineering", "domain", "conception de prompts"),
    ("fine-tuning", "domain", "adaptation de modèles"),
    ("MLOps", "domain", "industrialisation du ML"),
]


def _label(term: str) -> str:
    key = term.casefold()
    if key in SOFT:
        return "soft_skill"
    if key in LANGUAGES:
        return "language"
    if key in DOMAINS:
        return "domain"
    return "technology"


def build() -> list[dict[str, Any]]:
    terms: dict[str, dict[str, Any]] = {}

    def add(term: str, label: str, source: str, contextual: bool = False) -> None:
        key = term.casefold()
        if key in terms:
            terms[key]["sources"] = sorted({*terms[key]["sources"], source})
            return
        terms[key] = {"term": term, "label": label, "sources": [source], "contextual": contextual}

    for version in ("offer-eval-v1", "offer-eval-v2"):
        offers = json.loads((ROOT / version / "offers.json").read_text(encoding="utf-8"))
        for offer in offers["offers"]:
            gold = offer["gold"]
            for strength in ("mandatory", "optional", "mentioned"):
                for term in gold.get(strength, []):
                    add(term, _label(term), f"{version}:gold")
            for trap in gold.get("traps", []):
                if trap in CONTEXTUAL:
                    add(trap, "technology", f"{version}:trap", contextual=True)
                elif trap.casefold() not in terms:
                    add(trap, "noise", f"{version}:trap")
    specs = json.loads((ROOT / "cv-eval-v1" / "cvs.json").read_text(encoding="utf-8"))["cvs"]
    for spec in specs:
        for section in spec["sections"]:
            if section["kind"] == "skills":
                for group in section["groups"]:
                    for item in group["items"]:
                        name = item if isinstance(item, str) else item["name"]
                        add(name, _label(name), "cv-eval-v1:skills")
            items = section.get("items", []) + [
                i for sub in section.get("subsections", []) for i in sub["items"]
            ]
            for item in items:
                if isinstance(item, dict):
                    for tech in item.get("technologies", []):
                        add(tech, _label(tech), "cv-eval-v1:technologies")
    for term, label, why in CURATED:
        add(term, label, f"curated: {why}")
    return sorted(terms.values(), key=lambda t: (t["label"], t["term"].casefold()))


def main() -> None:
    terms = build()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "corpus": "skill-eval-v1",
        "note": "Synthetic terms, no personal data. Built by scripts/build_skill_eval.py.",
        "labels": ["technology", "domain", "soft_skill", "language", "noise"],
        "terms": terms,
    }
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    counts: dict[str, int] = {}
    for term in terms:
        counts[term["label"]] = counts.get(term["label"], 0) + 1
    print(f"{len(terms)} termes -> {OUT}: {counts}")


if __name__ == "__main__":
    main()
