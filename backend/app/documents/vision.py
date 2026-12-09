"""Image -> text with a local vision-language model through Ollama (user's choice,
2026-12-07: qwen2.5vl:3b on every image offer, cross-checked by Tesseract).

Measured on 40 synthetic degraded captures (scripts/benchmark_ocr.py): technologies found
82 % with Tesseract + correction, 98 % with the VLM + correction (30 % -> 95 % on blurred
images), but the VLM once wrote two real yet absent names (Python, Celery) where it could
not read. Its text is therefore never trusted alone: see app/offers/crossread.py.

Same safety rules as the other Ollama calls: local URL only (validated in settings), no
proxy, no redirect, bounded response. The image is sent as given; Tesseract has already
validated its format and size in its isolated child process. Nothing is written to disk.
"""

import base64
import json
from typing import Protocol
from urllib.error import URLError
from urllib.request import ProxyHandler, Request, build_opener

from app.llm.providers import _NoRedirect

PROMPT = (
    "Transcris exactement tout le texte de cette image, ligne par ligne, dans l'ordre de "
    "lecture. Recopie chaque mot tel qu'il est écrit, sans corriger, sans traduire, sans "
    "résumer et sans rien ajouter. Réponds seulement par le texte."
)
MAX_RESPONSE_BYTES = 2_000_000


class VisionError(Exception):
    pass


class VisionReader(Protocol):
    model: str

    def read(self, image: bytes) -> str: ...


class OllamaVision:
    def __init__(
        self, base_url: str, model: str, timeout_seconds: float, max_tokens: int = 2048
    ) -> None:
        self.base_url = base_url
        self.model = model
        self.timeout_seconds = timeout_seconds
        self.max_tokens = max_tokens

    def read(self, image: bytes) -> str:
        payload = {
            "model": self.model,
            "messages": [
                {"role": "user", "content": PROMPT, "images": [base64.b64encode(image).decode()]}
            ],
            "stream": False,
            "keep_alive": "10m",
            # Temperature 0: a transcription, not a creation; same image, same text.
            "options": {"temperature": 0, "num_predict": self.max_tokens},
        }
        request = Request(
            self.base_url + "/api/chat",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with build_opener(ProxyHandler({}), _NoRedirect()).open(
                request, timeout=self.timeout_seconds
            ) as response:
                raw = response.read(MAX_RESPONSE_BYTES + 1)
        except (URLError, OSError):
            raise VisionError("vision_unreachable_or_timeout") from None
        if len(raw) > MAX_RESPONSE_BYTES:
            raise VisionError("vision_response_too_large")
        try:
            text = json.loads(raw)["message"]["content"]
        except (ValueError, KeyError, TypeError):
            raise VisionError("vision_malformed_response") from None
        if not isinstance(text, str):
            raise VisionError("vision_malformed_response")
        return text.strip()
