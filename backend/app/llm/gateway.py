"""Single entry point for structured LLM calls.

Responsibilities kept here (and out of business code):
- exact-match caching of validated outputs,
- stable context-window buckets so the local server never reloads the model,
- schema-constrained decoding + Pydantic validation as the authoritative gate,
- one bounded repair round-trip on invalid output,
- per-call usage records (tokens, latency, cache hits) for benchmarks.
"""

import json
from threading import Lock
from time import perf_counter
from typing import TYPE_CHECKING, TypeVar

from pydantic import BaseModel, ValidationError

from app.llm.cache import NAMESPACE, ResponseCache, cache_key
from app.llm.providers import LlmProvider, ProviderError
from app.llm.types import CallRecord, ChatMessage, CompletionRequest
from app.security.guard import report, screen

if TYPE_CHECKING:
    from app.cache import CacheBackends
    from app.core.config import Settings

T = TypeVar("T", bound=BaseModel)

CONTEXT_BUCKETS = (4096, 8192)
CHARS_PER_TOKEN = 3  # Conservative for FR/EN text with JSON; only used for bucketing.
MAX_OUTPUT_TOKENS = 3000  # ceiling of the one retry after a truncated answer


# Small string bounds stay in the grammar: they hard-stop repetition loops inside a value
# (measured: 4/4 valid sections with bounds vs 2/4 without on qwen3:4b-instruct).
# Large bounds and maxItems are stripped: long nested repetitions can exceed Ollama's
# grammar complexity limit. Pydantic re-validates every bound after generation.
GRAMMAR_MAX_LENGTH = 200


def generation_schema(model: type[BaseModel]) -> dict[str, object]:
    schema = model.model_json_schema()

    def strip(value: object) -> None:
        if isinstance(value, dict):
            for key in ("maxItems", "minItems", "title", "description", "default"):
                if not isinstance(value.get(key), dict):
                    value.pop(key, None)
            bound = value.get("maxLength")
            if isinstance(bound, int) and bound > GRAMMAR_MAX_LENGTH:
                value.pop("maxLength")
            for child in value.values():
                strip(child)
        elif isinstance(value, list):
            for child in value:
                strip(child)

    strip(schema)
    return schema


def _screened(message: ChatMessage, task: str) -> ChatMessage:
    if message.role != "user":
        return message
    screening = screen(message.content)
    report(screening, task)
    if not screening.suspicious:
        return message
    return message.model_copy(update={"content": screening.text})


def context_bucket(messages: list[ChatMessage], max_tokens: int) -> int | None:
    estimate = sum(len(m.content) for m in messages) // CHARS_PER_TOKEN + max_tokens + 256
    return next((size for size in CONTEXT_BUCKETS if estimate <= size), None)


class LlmGateway:
    def __init__(
        self,
        provider: LlmProvider,
        model: str,
        cache: ResponseCache | None = None,
        max_repairs: int = 1,
    ) -> None:
        self.provider = provider
        self.model = model
        self.cache = cache if cache is not None else ResponseCache()
        self.max_repairs = max_repairs
        self.records: list[CallRecord] = []
        self._lock = Lock()

    def _record(self, record: CallRecord) -> CallRecord:
        with self._lock:
            self.records.append(record)
        return record

    def structured(
        self,
        *,
        task: str,
        prompt_version: str,
        messages: list[ChatMessage],
        output: type[T],
        max_tokens: int = 1024,
        cv_free: bool = False,
    ) -> tuple[T | None, CallRecord]:
        """`cv_free`: the messages hold no CV data (offer text only), cached longer."""
        started = perf_counter()
        # Untrusted documents travel in user messages: screened before any model reads them.
        messages = [_screened(message, task) for message in messages]
        record = CallRecord(
            task=task,
            model=self.model,
            prompt_version=prompt_version,
            cache_hit=False,
            status="ok",
        )
        context = context_bucket(messages, max_tokens)
        if context is None:
            record.status, record.error = "provider_error", "input_exceeds_context_budget"
            return None, self._record(record)
        request = CompletionRequest(
            model=self.model,
            messages=messages,
            json_schema=generation_schema(output),
            max_tokens=max_tokens,
            context_tokens=context,
        )
        key = cache_key(request, prompt_version)
        cached = self.cache.get(key)
        if cached is not None:
            record.cache_hit = True
            record.latency_ms = round((perf_counter() - started) * 1000, 3)
            return output.model_validate_json(cached), self._record(record)

        conversation = list(messages)
        for attempt in range(self.max_repairs + 1):
            record.attempts = attempt + 1
            try:
                completion = self.provider.complete(
                    request.model_copy(update={"messages": conversation})
                )
            except ProviderError as error:
                record.status, record.error = "provider_error", str(error)
                # The answer ran out of tokens: same question, a larger budget, once. Dropping
                # it lost a whole section (an offer's requirements) and, since failures are
                # not cached, paid for it again on every search (measured 2026-12-11).
                larger = min(MAX_OUTPUT_TOKENS, request.max_tokens * 2)
                bigger = context_bucket(messages, larger)
                if (
                    str(error) == "provider_output_truncated"
                    and attempt < self.max_repairs
                    and larger > request.max_tokens
                    and bigger is not None
                ):
                    request = request.model_copy(
                        update={"max_tokens": larger, "context_tokens": bigger}
                    )
                    conversation = list(messages)
                    continue
                break
            record.prompt_tokens += completion.prompt_tokens or 0
            record.completion_tokens += completion.completion_tokens or 0
            record.load_ms += completion.load_ms or 0
            record.prompt_ms += completion.prompt_ms or 0
            try:
                parsed = output.model_validate_json(completion.content)
            except ValidationError as error:
                record.status, record.error = "invalid_output", "schema_validation_failed"
                # Locations and error types only: enough to repair, nothing echoed back.
                problems = sorted(
                    {f"{'.'.join(map(str, e['loc']))}: {e['type']}" for e in error.errors()}
                )[:10]
                conversation = [
                    *messages,
                    ChatMessage(role="assistant", content=completion.content[:4000]),
                    ChatMessage(
                        role="user",
                        content="The JSON is invalid for the schema ("
                        + "; ".join(problems)
                        + "). Return the corrected JSON only.",
                    ),
                ]
                continue
            record.status, record.error = "ok", None
            value = json.dumps(parsed.model_dump(mode="json"), ensure_ascii=False)
            self.cache.put(key, value, cv_free=cv_free)
            record.latency_ms = round((perf_counter() - started) * 1000, 3)
            return parsed, self._record(record)
        record.latency_ms = round((perf_counter() - started) * 1000, 3)
        return None, self._record(record)


def gateway_from_settings(
    settings: "Settings", backends: "CacheBackends | None" = None
) -> LlmGateway:
    from app.llm.providers import OllamaProvider

    tiered = (
        backends.cache(f"{NAMESPACE}:{settings.ollama_model}", settings.llm_cache_entries)
        if backends is not None
        else None
    )
    return LlmGateway(
        OllamaProvider(settings.ollama_url, settings.llm_request_timeout_seconds),
        settings.ollama_model,
        ResponseCache(settings.llm_cache_entries, tiered, settings.offer_cache_ttl_seconds),
    )
