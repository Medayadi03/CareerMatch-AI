"""Cascade routing: try the cheapest model first, escalate only when its answer fails.

'Fails' = invalid/unavailable output, or rejected by a caller-supplied acceptance check
(for extraction: too many values not found in the source). Most calls never escalate,
so the average cost stays close to the small model while hard cases get the big one.
"""

from collections.abc import Callable
from typing import TypeVar

from pydantic import BaseModel

from app.cache import CacheBackends
from app.core.config import Settings
from app.llm.gateway import LlmGateway, gateway_from_settings
from app.llm.types import CallRecord, ChatMessage

T = TypeVar("T", bound=BaseModel)


class CascadeRouter:
    def __init__(self, tiers: list[LlmGateway]) -> None:
        if not tiers:
            raise ValueError("At least one model tier is required")
        self.tiers = tiers

    @property
    def model(self) -> str:
        return " -> ".join(tier.model for tier in self.tiers)

    def structured(
        self,
        *,
        task: str,
        prompt_version: str,
        messages: list[ChatMessage],
        output: type[T],
        max_tokens: int = 1024,
        accept: Callable[[T], bool] | None = None,
        cv_free: bool = False,
    ) -> tuple[T | None, list[CallRecord], str | None]:
        """Return (result, one record per tier tried, model that produced the result)."""
        records: list[CallRecord] = []
        fallback: tuple[T, str] | None = None
        for tier in self.tiers:
            result, record = tier.structured(
                task=task,
                prompt_version=prompt_version,
                messages=messages,
                output=output,
                max_tokens=max_tokens,
                cv_free=cv_free,
            )
            records.append(record)
            if result is None:
                continue
            if accept is None or accept(result):
                return result, records, tier.model
            fallback = fallback or (result, tier.model)
        # No tier passed the check: keep the first valid answer, verification still applies.
        if fallback:
            return fallback[0], records, fallback[1]
        return None, records, None


def router_from_settings(
    settings: Settings, backends: CacheBackends | None = None
) -> CascadeRouter:
    tiers = [gateway_from_settings(settings, backends)]
    if settings.llm_fallback_model and settings.llm_fallback_model != settings.ollama_model:
        tiers.append(
            gateway_from_settings(
                settings.model_copy(update={"ollama_model": settings.llm_fallback_model}),
                backends,
            )
        )
    return CascadeRouter(tiers)
