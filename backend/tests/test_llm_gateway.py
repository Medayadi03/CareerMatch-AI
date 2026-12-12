import json

from pydantic import BaseModel, Field

from app.llm.cache import ResponseCache
from app.llm.gateway import LlmGateway, generation_schema
from app.llm.providers import ProviderError
from app.llm.types import ChatMessage, Completion, CompletionRequest, summarize


class Answer(BaseModel):
    value: str = Field(max_length=20)
    items: list[str] = Field(default_factory=list, max_length=3)
    text: str = Field(default="", max_length=5000)


class ScriptedProvider:
    name = "scripted"

    def __init__(self, *outputs: str | Exception) -> None:
        self.outputs = list(outputs)
        self.requests: list[CompletionRequest] = []

    def complete(self, request: CompletionRequest) -> Completion:
        self.requests.append(request)
        output = self.outputs.pop(0)
        if isinstance(output, Exception):
            raise output
        return Completion(content=output, prompt_tokens=10, completion_tokens=5)


MESSAGES = [ChatMessage(role="system", content="s"), ChatMessage(role="user", content="u")]


def call(gateway: LlmGateway) -> tuple[Answer | None, object]:
    return gateway.structured(task="t", prompt_version="v1", messages=MESSAGES, output=Answer)


def test_second_identical_call_is_served_from_cache_without_tokens() -> None:
    provider = ScriptedProvider('{"value": "ok"}')
    gateway = LlmGateway(provider, "m")
    first, first_record = call(gateway)
    second, second_record = call(gateway)
    assert first == second == Answer(value="ok")
    assert len(provider.requests) == 1
    totals = summarize(gateway.records)
    assert (totals.calls, totals.cache_hits, totals.provider_requests) == (2, 1, 1)
    assert (totals.prompt_tokens, totals.completion_tokens) == (10, 5)


def test_prompt_version_is_part_of_the_cache_key() -> None:
    provider = ScriptedProvider('{"value": "a"}', '{"value": "b"}')
    gateway = LlmGateway(provider, "m")
    call(gateway)
    result, _ = gateway.structured(task="t", prompt_version="v2", messages=MESSAGES, output=Answer)
    assert result == Answer(value="b")


def test_invalid_output_is_repaired_once_without_echoing_values() -> None:
    provider = ScriptedProvider('{"wrong": 1}', '{"value": "fixed"}')
    result, record = call(LlmGateway(provider, "m"))
    assert result == Answer(value="fixed")
    assert record.attempts == 2 and record.status == "ok"  # type: ignore[attr-defined]
    repair = provider.requests[1].messages[-1].content
    assert "value: missing" in repair


def test_persistently_invalid_output_fails_and_is_not_cached() -> None:
    provider = ScriptedProvider("not json", "still not json", '{"value": "later"}')
    gateway = LlmGateway(provider, "m")
    result, record = call(gateway)
    assert result is None and record.status == "invalid_output"  # type: ignore[attr-defined]
    assert call(gateway)[0] == Answer(value="later")


def test_provider_errors_are_reported_not_raised() -> None:
    gateway = LlmGateway(ScriptedProvider(ProviderError("provider_unreachable_or_timeout")), "m")
    result, record = call(gateway)
    assert result is None
    assert record.error == "provider_unreachable_or_timeout"  # type: ignore[attr-defined]


def test_oversized_input_never_reaches_the_provider() -> None:
    provider = ScriptedProvider()
    huge = [ChatMessage(role="user", content="x" * 40_000)]
    result, record = LlmGateway(provider, "m").structured(
        task="t", prompt_version="v", messages=huge, output=Answer
    )
    assert result is None and record.error == "input_exceeds_context_budget"
    assert provider.requests == []


def test_context_window_is_a_stable_bucket() -> None:
    provider = ScriptedProvider('{"value": "a"}')
    call(LlmGateway(provider, "m"))
    assert provider.requests[0].context_tokens == 4096


def test_generation_schema_keeps_small_string_bounds_only() -> None:
    schema = json.dumps(generation_schema(Answer))
    assert '"maxLength": 20' in schema
    assert "5000" not in schema and "maxItems" not in schema


def test_zero_capacity_cache_disables_caching() -> None:
    provider = ScriptedProvider('{"value": "a"}', '{"value": "a"}')
    gateway = LlmGateway(provider, "m", ResponseCache(0))
    call(gateway)
    call(gateway)
    assert len(provider.requests) == 2


def test_truncated_answer_is_asked_again_once_with_a_larger_budget() -> None:
    # Measured 2026-12-11: a dense skills line ran out of tokens on every search.
    provider = ScriptedProvider(ProviderError("provider_output_truncated"), '{"value": "ok"}')
    gateway = LlmGateway(provider, "m")
    result, record = gateway.structured(
        task="t", prompt_version="v1", messages=MESSAGES, output=Answer, max_tokens=500
    )
    assert result == Answer(value="ok")
    assert [r.max_tokens for r in provider.requests] == [500, 1000]
    assert (record.status, record.attempts) == ("ok", 2)
    # Cached under the original question: the next search pays nothing.
    again, again_record = gateway.structured(
        task="t", prompt_version="v1", messages=MESSAGES, output=Answer, max_tokens=500
    )
    assert again == result and again_record.cache_hit and len(provider.requests) == 2


def test_truncated_twice_gives_up_and_other_provider_errors_are_not_retried() -> None:
    truncated = ScriptedProvider(*[ProviderError("provider_output_truncated")] * 2)
    result, record = LlmGateway(truncated, "m").structured(
        task="t", prompt_version="v1", messages=MESSAGES, output=Answer
    )
    assert result is None and record.error == "provider_output_truncated"
    assert len(truncated.requests) == 2
    down = ScriptedProvider(ProviderError("provider_unreachable_or_timeout"))
    assert call(LlmGateway(down, "m"))[0] is None and len(down.requests) == 1
