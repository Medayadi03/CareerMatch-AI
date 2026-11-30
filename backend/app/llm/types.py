"""Provider-neutral request/response contracts and per-call accounting."""

from typing import Literal

from pydantic import BaseModel, Field


class ChatMessage(BaseModel):
    role: Literal["system", "user", "assistant"]
    content: str


class CompletionRequest(BaseModel):
    model: str
    messages: list[ChatMessage]
    json_schema: dict[str, object] | None = None
    temperature: float = 0
    max_tokens: int = Field(default=1024, gt=0)
    context_tokens: int = Field(default=4096, gt=0)


class Completion(BaseModel):
    content: str
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    provider_latency_ms: float | None = None
    load_ms: float | None = None
    # Prefill time: drops when the server reuses a cached prompt prefix.
    prompt_ms: float | None = None


class CallRecord(BaseModel):
    """One logical gateway call; `attempts` > 1 means a repair round-trip was paid for."""

    task: str
    model: str
    prompt_version: str
    cache_hit: bool
    status: Literal["ok", "invalid_output", "provider_error"]
    attempts: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    latency_ms: float = 0
    load_ms: float = 0
    prompt_ms: float = 0
    error: str | None = None


class UsageTotals(BaseModel):
    calls: int = 0
    cache_hits: int = 0
    provider_requests: int = 0
    failures: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    latency_ms: float = 0


def summarize(records: list[CallRecord]) -> UsageTotals:
    return UsageTotals(
        calls=len(records),
        cache_hits=sum(r.cache_hit for r in records),
        provider_requests=sum(r.attempts for r in records),
        failures=sum(r.status != "ok" for r in records),
        prompt_tokens=sum(r.prompt_tokens for r in records),
        completion_tokens=sum(r.completion_tokens for r in records),
        latency_ms=round(sum(r.latency_ms for r in records), 3),
    )
