"""Usage: python -m app.documents path/to/resume.pdf."""

import argparse
import json
import sys
from pathlib import Path
from time import perf_counter

import pymupdf

from app.core.config import Settings
from app.documents.models import ParsingLimits
from app.documents.parser import PdfParsingError, parse_pdf_file
from app.documents.pipeline import analyze_document
from app.llm.routing import router_from_settings


def main() -> int:
    parser = argparse.ArgumentParser(description="Extraire le texte d'un CV PDF local en JSON.")
    parser.add_argument("pdf", type=Path)
    parser.add_argument(
        "--output",
        type=Path,
        help="Enregistrer le JSON localement, sans écraser un fichier existant.",
    )
    parser.add_argument(
        "--analyze",
        action="store_true",
        help="Analyser disposition, colonnes, hiérarchie et profil avec preuves en une passe.",
    )
    parser.add_argument("--max-bytes", type=int, default=10 * 1024 * 1024)
    parser.add_argument("--hybrid", action="store_true", help="Ajouter spaCy et Ollama local.")
    parser.add_argument(
        "--llm",
        action="store_true",
        help="Extraction par section avec Ollama local, valeurs vérifiées (recommandé).",
    )
    parser.add_argument(
        "--model",
        choices=["qwen3:4b", "qwen3:4b-instruct", "qwen3:8b"],
        help="Modèle Ollama local pour --hybrid, sans téléchargement automatique.",
    )
    parser.add_argument("--max-pages", type=int, default=20)
    parser.add_argument("--max-characters", type=int, default=200_000)
    args = parser.parse_args()
    if args.model and not (args.hybrid or args.llm):
        parser.error("--model nécessite --hybrid ou --llm")
    if min(args.max_bytes, args.max_pages, args.max_characters) <= 0:
        parser.error("Les limites doivent être strictement positives.")
    limits = ParsingLimits(
        max_bytes=args.max_bytes,
        max_pages=args.max_pages,
        max_characters=args.max_characters,
    )
    # Native parser diagnostics can include document details; suppress in this local process.
    pymupdf.TOOLS.mupdf_display_errors(False)
    pymupdf.TOOLS.mupdf_display_warnings(False)
    settings = Settings(ollama_model=args.model) if args.model else Settings()
    started = perf_counter()
    try:
        result = parse_pdf_file(args.pdf, limits)
    except PdfParsingError as error:
        print(json.dumps({"error": error.code, "message": str(error)}), file=sys.stderr)
        return 2
    # ASCII escaping keeps JSON portable on Windows terminals with legacy encodings.
    output = (
        analyze_document(
            result,
            hybrid_settings=settings if args.hybrid else None,
            gateway=router_from_settings(settings) if args.llm else None,
            max_parallel=settings.llm_max_parallel,
            prompt_style=settings.llm_prompt_style,
        ).model_dump()
        if args.analyze or args.hybrid or args.llm
        else result.model_dump()
    )
    if args.output:
        try:
            with args.output.open("x", encoding="utf-8") as destination:
                json.dump(output, destination, ensure_ascii=False, indent=2)
        except OSError:
            print(
                json.dumps(
                    {
                        "error": "output_unavailable",
                        "message": "Sortie inaccessible ou fichier déjà existant.",
                    }
                ),
                file=sys.stderr,
            )
            return 2
    else:
        print(json.dumps(output, ensure_ascii=True, indent=2))
    print(json.dumps({"duration_ms": round((perf_counter() - started) * 1000, 3)}), file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
