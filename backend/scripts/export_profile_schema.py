"""Export the current profile contract without removing earlier schema versions."""

import json
from pathlib import Path

from app.documents.profile_models import ResumeProfile


def main() -> None:
    target = Path(__file__).resolve().parents[2] / "docs/schemas/resume-profile-v3.schema.json"
    target.write_text(
        json.dumps(ResumeProfile.model_json_schema(), indent=2) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    main()
