"""Known local models and the hard constraints used before any quality benchmark.

Selection is two-stage (see docs/MODEL_SELECTION.md):
1. hard filters here (privacy, memory, controllable output) -> candidate list;
2. measured quality/latency/tokens per task on the evaluation corpus -> routing order.
"""

from pydantic import BaseModel


def runtime_overhead_gb(params_b: float) -> float:
    """KV cache + compute buffers at a 4096-token context; grows with model depth/width.

    Calibrated on the RTX 4050 (`ollama ps`): qwen3:4b-instruct used 3.2 GB for 2.5 GB of
    weights -> 0.4 + 0.08 * 4.0 = 0.72 GB. An approximation, not a guarantee.
    """
    return 0.4 + 0.08 * params_b


class ModelProfile(BaseModel):
    name: str
    params_b: float
    weights_gb: float
    can_disable_thinking: bool
    structured_output: bool = True
    notes: str = ""


KNOWN_MODELS: dict[str, ModelProfile] = {
    "qwen3:4b-instruct": ModelProfile(
        name="qwen3:4b-instruct",
        params_b=4.0,
        weights_gb=2.5,
        can_disable_thinking=True,
        notes="Instruct variant: no hidden reasoning tokens.",
    ),
    "qwen3:8b": ModelProfile(
        name="qwen3:8b",
        params_b=8.2,
        weights_gb=5.2,
        can_disable_thinking=True,
        notes="Hybrid reasoning model, used with think=false.",
    ),
    "qwen2.5-coder:7b": ModelProfile(
        name="qwen2.5-coder:7b",
        params_b=7.6,
        weights_gb=4.7,
        can_disable_thinking=True,
        notes="Code-tuned; strong at JSON, weaker on French prose.",
    ),
    "deepseek-r1:8b": ModelProfile(
        name="deepseek-r1:8b",
        params_b=8.2,
        weights_gb=5.2,
        can_disable_thinking=False,
        notes="Reasoning model: always pays for thinking tokens.",
    ),
}


def hard_filter(profile: ModelProfile, vram_gb: float) -> list[str]:
    """Reasons a model is excluded before benchmarking; empty list = candidate."""
    reasons: list[str] = []
    if not profile.can_disable_thinking:
        reasons.append("mandatory_reasoning_tokens_waste_budget")
    if not profile.structured_output:
        reasons.append("no_schema_constrained_output")
    if profile.weights_gb + runtime_overhead_gb(profile.params_b) > vram_gb:
        reasons.append("does_not_fit_gpu_memory_partial_cpu_offload")
    return reasons
