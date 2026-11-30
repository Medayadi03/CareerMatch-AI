"""Regenerate the public result contract after changing the hybrid models."""

import json
from pathlib import Path

from app.documents.hybrid_models import HybridReport


def main() -> None:
    target = Path(__file__).resolve().parents[2] / "docs/schemas/hybrid-report-v3.schema.json"
    target.write_text(
        json.dumps(HybridReport.model_json_schema(mode="serialization"), indent=2) + "\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
