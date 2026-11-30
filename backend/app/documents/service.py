import subprocess
import sys
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ValidationError

from app.documents.models import ParsingLimits
from app.documents.pipeline import ResumeAnalysis


class WorkerError(BaseModel):
    code: str
    message: str


class DocumentServiceError(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code


def analyze_isolated(
    content: bytes,
    limits: ParsingLimits,
    timeout: float,
    mode: Literal["rules", "hybrid"] = "rules",
) -> ResumeAnalysis:
    try:
        # run() kills and waits for the child on timeout. No PDF is written to disk here.
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "app.documents.worker",
                str(limits.max_bytes),
                str(limits.max_pages),
                str(limits.max_characters),
                mode,
            ],
            input=content,
            capture_output=True,
            timeout=timeout,
            check=False,
            cwd=Path(__file__).resolve().parents[2],
        )
    except subprocess.TimeoutExpired:
        raise DocumentServiceError(504, "parsing_timeout", "Délai d'analyse dépassé.") from None
    except OSError:
        raise DocumentServiceError(503, "parser_unavailable", "Analyse indisponible.") from None
    try:
        if result.returncode == 2:
            error = WorkerError.model_validate_json(result.stdout)
            status = (
                413 if error.code in {"file_too_large", "too_many_pages", "too_much_text"} else 422
            )
            raise DocumentServiceError(status, error.code, error.message)
        if result.returncode == 0:
            return ResumeAnalysis.model_validate_json(result.stdout)
    except ValidationError:
        pass
    # Do not echo stderr: native parser failures may contain document details.
    raise DocumentServiceError(500, "parsing_failed", "L'analyse n'a pas pu aboutir.")
