"""Benchmark: how well are technologies read on degraded offer captures?

Synthetic offer cards (no real data) are rendered, degraded (low resolution, blur, JPEG),
then read by:
  tesseract       Tesseract as in production, raw text
  tesseract+fix   + the deterministic correction of ADR-027 (production today)
  vlm             a local vision-language model through Ollama (raw transcription)
  vlm+fix         + the same deterministic correction
  hybride         production since 2026-12-07: vlm+fix text, a technology counts only if
                  Tesseract also read it (app/offers/crossread.py); the others are
                  'à confirmer' (shown, not scored) and listed under 'rejetées'
Metrics per pipeline and degradation:
  recall   share of the card's technologies found in the text (whole word, case ignored)
  false    technologies of the lexicon found in the text but written nowhere on the card
           (misread into another tool, or invented)
  cer      character error rate of the whole text (Levenshtein / gold length)
  seconds  mean reading time per image

Run inside the backend container (Tesseract and Ollama are there):
  docker cp backend/scripts/benchmark_ocr.py careermatch-backend-1:/tmp/b.py
  docker exec -e PYTHONPATH=/app careermatch-backend-1 python /tmp/b.py --vlm qwen2.5vl:3b
"""

import argparse
import base64
import json
import re
import time
import urllib.request
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from statistics import mean

import pymupdf

from app.documents.ocr import fix_ocr_text, run_ocr
from app.offers.crossread import witnessed
from app.offers.verification import closest_technology, technology_lexicon

CARDS = [
    ("Copilote IA pour les propositions commerciales",
     ["n8n", "LangGraph", "FastAPI", "Qdrant", "React"]),
    ("Plateforme MLOps de suivi des modèles",
     ["MLflow", "Kubernetes", "Docker", "PostgreSQL", "Grafana"]),
    ("Détection de défauts par vision",
     ["PyTorch", "OpenCV", "YOLO", "FastAPI", "MongoDB"]),
    ("Assistant documentaire RAG",
     ["LlamaIndex", "Pinecone", "Hugging Face", "Next.js", "TypeScript"]),
    ("Pipeline de données temps réel",
     ["Kafka", "Spark", "Airflow", "Elasticsearch", "Terraform"]),
    ("Tableau de bord commercial",
     ["Power BI", "scikit-learn", "XGBoost", "pandas", "Django"]),
    ("Supervision de sécurité réseau",
     ["Wireshark", "Splunk", "Prometheus", "Ansible", "GitHub Actions"]),
    ("Application web de réservation",
     ["Angular", "Node.js", "Redis", "TensorFlow", "Keras"]),
]  # fmt: skip
DESCRIPTION = (
    "Pour les équipes métier, la solution analyse les demandes, extrait les exigences et "
    "propose une réponse. Le résultat est contrôlé et validé avant tout envoi."
)
OBJECTIVES = [
    "Importer et analyser les données",
    "Orchestrer les traitements",
    "Valider les livrables",
]
PROMPT = (
    "Transcris exactement tout le texte de cette image, ligne par ligne, dans l'ordre de "
    "lecture. Recopie chaque mot tel qu'il est écrit, sans corriger, sans traduire, sans "
    "résumer et sans rien ajouter. Réponds seulement par le texte."
)


def card_lines(title: str, techs: list[str]) -> list[tuple[str, float, bool]]:
    lines = [("#AI-PROJECT", 6.5, True), (title, 11, True), ("Description", 8, True)]
    words, current = DESCRIPTION.split(), ""
    for word in words:
        if len(current) + len(word) > 62:
            lines.append((current.strip(), 7, False))
            current = ""
        current += word + " "
    lines += [(current.strip(), 7, False), ("Objectifs", 8, True)]
    lines += [(f"• {o}", 7, False) for o in OBJECTIVES]
    lines += [("Technologies", 7, True), (", ".join(techs), 7, False)]
    lines += [("Durée 6 mois · Plateforme Web · Profils 2 stagiaires BAC+5", 6.5, False)]
    return lines


def render(title: str, techs: list[str]) -> tuple[pymupdf.Document, str]:
    doc = pymupdf.open()
    page = doc.new_page(width=300, height=300)
    y = 22.0
    gold = []
    for text, size, bold in card_lines(title, techs):
        page.insert_text((14, y), text, fontsize=size, fontname="hebo" if bold else "helv")
        gold.append(text)
        y += size + 6
    return doc, "\n".join(gold)


def degrade(doc: pymupdf.Document, kind: str) -> bytes:
    page = doc[0]
    if kind == "net-200dpi":
        return bytes(page.get_pixmap(dpi=200).tobytes("png"))
    if kind == "petit-110dpi":
        return bytes(page.get_pixmap(dpi=110).tobytes("png"))
    if kind == "petit-90dpi":
        return bytes(page.get_pixmap(dpi=90).tobytes("png"))
    if kind == "flou-x3":
        # Downscale 3x then back up: the soft, smeared look of a zoomed screenshot.
        small = page.get_pixmap(dpi=60)
        return bytes(pymupdf.Pixmap(small, small.width * 3, small.height * 3, None).tobytes("png"))
    if kind == "jpeg-q30-110dpi":
        return bytes(page.get_pixmap(dpi=110).tobytes("jpeg", jpg_quality=30))
    raise ValueError(kind)


DEGRADATIONS = ["net-200dpi", "petit-110dpi", "petit-90dpi", "flou-x3", "jpeg-q30-110dpi"]


def _found(text: str, name: str) -> bool:
    words = r"\s*".join(re.escape(w) for w in name.split())
    return re.search(rf"(?<![\w.]){words}(?![\w])", text, re.IGNORECASE) is not None


def _cer(text: str, gold: str) -> float:
    a, b = " ".join(text.split()), " ".join(gold.split())
    previous = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        current = [i]
        for j, cb in enumerate(b, 1):
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (ca != cb)))
        previous = current
    return previous[-1] / max(len(b), 1)


def tesseract(data: bytes) -> str:
    return run_ocr(data, "fra+eng", 60).text


def vlm_reader(url: str, model: str) -> Callable[[bytes], str]:
    def read(data: bytes) -> str:
        body = {
            "model": model,
            "messages": [
                {"role": "user", "content": PROMPT, "images": [base64.b64encode(data).decode()]}
            ],
            "stream": False,
            "keep_alive": "10m",
            "options": {"temperature": 0, "num_predict": 600},
        }
        request = urllib.request.Request(
            f"{url}/api/chat", json.dumps(body).encode(), {"Content-Type": "application/json"}
        )
        with urllib.request.urlopen(request, timeout=300) as response:
            return str(json.load(response)["message"]["content"])

    return read


def fixed(text: str) -> str:
    return fix_ocr_text(text, technology_lexicon(), closest_technology)[0]


@dataclass
class Row:
    card: str
    degradation: str
    pipeline: str
    recall: float
    missed: list[str]
    false: list[str]
    cer: float
    seconds: float
    text: str
    rejected: list[str] = field(default_factory=list)


def row(
    card: str,
    kind: str,
    pipeline: str,
    text: str,
    gold: str,
    techs: list[str],
    lexicon: list[str],
    seconds: float,
) -> Row:
    false = [t for t in lexicon if _found(text, t) and not _found(gold, t) and len(t) > 2]
    return Row(
        card, kind, pipeline, sum(_found(text, t) for t in techs) / len(techs),
        [t for t in techs if not _found(text, t)], false, _cer(text, gold), seconds, text,
    )  # fmt: skip


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--vlm", default=None, help="Ollama vision model, e.g. qwen2.5vl:3b")
    parser.add_argument("--url", default="http://ollama:11434")
    parser.add_argument("--json", default=None, help="Write raw results here")
    args = parser.parse_args()
    readers: dict[str, Callable[[bytes], str]] = {"tesseract": tesseract}
    if args.vlm:
        readers["vlm"] = vlm_reader(args.url, args.vlm)
    lexicon = list(technology_lexicon().values())
    rows: list[Row] = []
    for title, techs in CARDS:
        doc, gold = render(title, techs)
        for kind in DEGRADATIONS:
            image = degrade(doc, kind)
            texts: dict[str, str] = {}
            for reader_name, reader in readers.items():
                start = time.perf_counter()
                raw = reader(image)
                seconds = time.perf_counter() - start
                for name, text in ((reader_name, raw), (f"{reader_name}+fix", fixed(raw))):
                    texts[name] = text
                    rows.append(row(title, kind, name, text, gold, techs, lexicon, seconds))
            if "vlm" in readers:
                witness = texts["tesseract+fix"]
                text = texts["vlm+fix"]
                hybrid = row(title, kind, "hybride", text, gold, techs, lexicon, 0.0)
                kept = [t for t in techs if _found(text, t) and witnessed(t, witness)]
                hybrid.recall = len(kept) / len(techs)
                hybrid.missed = [t for t in techs if t not in kept]
                hybrid.rejected = [
                    t
                    for t in [*techs, *hybrid.false]
                    if _found(text, t) and not witnessed(t, witness)
                ]
                hybrid.false = [t for t in hybrid.false if witnessed(t, witness)]
                rows.append(hybrid)
        print(f"... {title}", flush=True)
    report(rows, list(readers))
    if args.json:
        with open(args.json, "w", encoding="utf-8") as handle:
            json.dump([asdict(r) for r in rows], handle, ensure_ascii=False, indent=1)


def report(rows: list[Row], readers: list[str]) -> None:
    pipelines = list(dict.fromkeys(r.pipeline for r in rows))
    print(f"\n{'dégradation':<17}" + "".join(f"{p:>24}" for p in pipelines))
    for kind in [*DEGRADATIONS, "TOTAL"]:
        cells = []
        for pipeline in pipelines:
            group = [r for r in rows if r.pipeline == pipeline and kind in {"TOTAL", r.degradation}]
            recall = mean(r.recall for r in group)
            false = sum(len(r.false) for r in group)
            cer = mean(r.cer for r in group)
            cells.append(f"{recall:6.0%} f={false:<2} cer={cer:4.2f}")
        print(f"{kind:<17}" + "".join(f"{c:>24}" for c in cells))
    for pipeline in readers:
        times = [r.seconds for r in rows if r.pipeline == pipeline]
        print(f"temps moyen {pipeline}: {mean(times):.1f} s/image")
    for pipeline in pipelines:
        counts: dict[str, int] = {}
        for r in rows:
            if r.pipeline == pipeline:
                for name in r.missed:
                    counts[name] = counts.get(name, 0) + 1
        top = sorted(counts.items(), key=lambda kv: -kv[1])[:8]
        print(f"manquées {pipeline}: {top}")
        falses = sorted({name for r in rows if r.pipeline == pipeline for name in r.false})
        print(f"fausses {pipeline}: {falses[:10]}")
    rejected = [(r.card, r.degradation, r.rejected) for r in rows if r.rejected]
    print(f"rejetées par la validation croisée ({len(rejected)} images): {rejected}")


if __name__ == "__main__":
    main()
