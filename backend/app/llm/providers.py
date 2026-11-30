"""Provider adapters. Only a loopback/Compose Ollama endpoint is implemented on purpose."""

import json
from typing import Protocol
from urllib.error import URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from app.llm.types import Completion, CompletionRequest


class ProviderError(Exception):
    """Safe error code only: never carries prompt or model content."""


class LlmProvider(Protocol):
    name: str

    def complete(self, request: CompletionRequest) -> Completion: ...


class _NoRedirect(HTTPRedirectHandler):
    # A redirect must never forward document content away from the configured server.
    def redirect_request(self, *args: object, **kwargs: object) -> None:
        return None


class OllamaProvider:
    name = "ollama"

    def __init__(self, base_url: str, timeout_seconds: float, keep_alive: str = "10m") -> None:
        self.base_url = base_url
        self.timeout_seconds = timeout_seconds
        self.keep_alive = keep_alive

    def complete(self, request: CompletionRequest) -> Completion:
        payload: dict[str, object] = {
            "model": request.model,
            "stream": False,
            "think": False,
            "keep_alive": self.keep_alive,
            # A constant num_ctx avoids Ollama reloading the model between calls.
            "options": {
                "temperature": request.temperature,
                "num_ctx": request.context_tokens,
                "num_predict": request.max_tokens,
            },
            "messages": [m.model_dump() for m in request.messages],
        }
        if request.json_schema is not None:
            payload["format"] = request.json_schema
        http_request = Request(
            self.base_url + "/api/chat",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with build_opener(ProxyHandler({}), _NoRedirect()).open(
                http_request, timeout=self.timeout_seconds
            ) as response:
                raw = response.read(1_000_001)
        except (URLError, OSError):
            raise ProviderError("provider_unreachable_or_timeout") from None
        if len(raw) > 1_000_000:
            raise ProviderError("provider_response_too_large")
        try:
            envelope = json.loads(raw)
            content = envelope["message"]["content"]
        except (ValueError, KeyError, TypeError):
            raise ProviderError("provider_malformed_envelope") from None
        if not isinstance(content, str):
            raise ProviderError("provider_malformed_envelope")
        if envelope.get("done_reason") == "length":
            raise ProviderError("provider_output_truncated")

        def count(key: str) -> int | None:
            value = envelope.get(key)
            return value if isinstance(value, int) and not isinstance(value, bool) else None

        total, load = count("total_duration"), count("load_duration")
        prefill = count("prompt_eval_duration")
        return Completion(
            content=content,
            prompt_tokens=count("prompt_eval_count"),
            completion_tokens=count("eval_count"),
            provider_latency_ms=total / 1e6 if total is not None else None,
            load_ms=load / 1e6 if load is not None else None,
            prompt_ms=prefill / 1e6 if prefill is not None else None,
        )
