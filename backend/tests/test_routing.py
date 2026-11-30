from pydantic import BaseModel

from app.llm.gateway import LlmGateway
from app.llm.providers import ProviderError
from app.llm.registry import KNOWN_MODELS, hard_filter
from app.llm.routing import CascadeRouter
from app.llm.types import ChatMessage, Completion, CompletionRequest


class Answer(BaseModel):
    value: str


class Scripted:
    name = "scripted"

    def __init__(self, output: str | Exception) -> None:
        self.output = output
        self.calls = 0

    def complete(self, request: CompletionRequest) -> Completion:
        self.calls += 1
        if isinstance(self.output, Exception):
            raise self.output
        return Completion(content=self.output, prompt_tokens=10, completion_tokens=2)


MESSAGES = [ChatMessage(role="user", content="x")]


def route(small: Scripted, large: Scripted, accept: object = None) -> tuple[object, ...]:
    router = CascadeRouter([LlmGateway(small, "small"), LlmGateway(large, "large")])
    return router.structured(
        task="t",
        prompt_version="v",
        messages=MESSAGES,
        output=Answer,
        accept=accept,  # type: ignore[arg-type]
    )


def test_accepted_small_model_answer_never_reaches_the_large_model() -> None:
    small, large = Scripted('{"value": "ok"}'), Scripted('{"value": "big"}')
    result, records, model = route(small, large)
    assert (result, model, large.calls) == (Answer(value="ok"), "small", 0)
    assert len(records) == 1  # type: ignore[arg-type]


def test_rejected_answer_escalates_to_the_next_tier() -> None:
    small, large = Scripted('{"value": "weak"}'), Scripted('{"value": "strong"}')
    result, records, model = route(small, large, accept=lambda a: a.value == "strong")
    assert (result, model) == (Answer(value="strong"), "large")
    assert len(records) == 2  # type: ignore[arg-type]


def test_unavailable_small_model_escalates() -> None:
    small = Scripted(ProviderError("provider_unreachable_or_timeout"))
    result, _, model = route(small, Scripted('{"value": "strong"}'))
    assert (result, model) == (Answer(value="strong"), "large")


def test_when_no_tier_passes_the_first_valid_answer_is_kept() -> None:
    small, large = Scripted('{"value": "a"}'), Scripted('{"value": "b"}')
    result, _, model = route(small, large, accept=lambda a: False)
    assert (result, model) == (Answer(value="a"), "small")


def test_hard_filters_exclude_reasoning_only_and_oversized_models() -> None:
    assert hard_filter(KNOWN_MODELS["qwen3:4b-instruct"], vram_gb=6.0) == []
    assert "mandatory_reasoning_tokens_waste_budget" in hard_filter(
        KNOWN_MODELS["deepseek-r1:8b"], vram_gb=24.0
    )
    assert "does_not_fit_gpu_memory_partial_cpu_offload" in hard_filter(
        KNOWN_MODELS["qwen3:8b"], vram_gb=6.0
    )
