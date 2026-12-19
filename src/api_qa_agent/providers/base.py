"""Base AIProvider protocol, pricing table, structured outputs, and error classes."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

from api_qa_agent.core.models import EndpointSpec, ProviderKind, TestScenario
from api_qa_agent.core.policy import BudgetState


class ProviderError(RuntimeError):
    """Base error raised by AI providers."""


class ProviderUnavailableError(ProviderError):
    """Raised when credentials are missing, SDK unavailable, or provider unreachable."""


# Published per-1M-token USD estimates (input, output) for cost accounting & pre-flight reservation
MODEL_PRICING_PER_1M: dict[str, tuple[float, float]] = {
    "deterministic": (0.0, 0.0),
    "gemini-2.5-flash": (0.15, 0.60),
    "gemini-2.5-pro": (1.25, 10.00),
    "claude-sonnet-4-20250514": (3.00, 15.00),
    "claude-3-5-haiku-latest": (0.80, 4.00),
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4o": (2.50, 10.00),
    "ollama": (0.0, 0.0),
}


def estimate_cost_usd(model_name: str, input_tokens: int, output_tokens: int) -> float:
    key = model_name.lower()
    in_price, out_price = MODEL_PRICING_PER_1M.get(key, (0.50, 2.00))
    if "ollama" in key or "llama" in key or "qwen" in key or "mistral" in key:
        in_price, out_price = (0.0, 0.0)
    return round((input_tokens / 1_000_000.0) * in_price + (output_tokens / 1_000_000.0) * out_price, 6)


@dataclass
class ProviderCallResult:
    data: Any
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    notes: list[str] = field(default_factory=list)


class AIProvider(ABC):
    """Uniform interface so all providers plug into the core engine without engine changes."""

    kind: ProviderKind
    model_name: str
    is_live: bool = False

    def __init__(self, model_name: str, budget: BudgetState | None = None) -> None:
        self.model_name = model_name
        self.budget = budget

    def _reserve(self, est_input_tokens: int = 2000, max_output_tokens: int = 1000) -> str | None:
        if not self.budget or not self.is_live:
            return None
        worst_case = estimate_cost_usd(self.model_name, est_input_tokens, max_output_tokens)
        return self.budget.reserve_cost(worst_case)

    def _settle(self, res_id: str | None, input_tokens: int, output_tokens: int) -> float:
        cost = estimate_cost_usd(self.model_name, input_tokens, output_tokens)
        if self.budget and res_id:
            self.budget.settle_cost(res_id, actual_usd=cost, tokens=input_tokens + output_tokens)
        return cost

    def _release(self, res_id: str | None) -> None:
        if self.budget and res_id:
            self.budget.release_reservation(res_id)

    @abstractmethod
    async def suggest_additional_scenarios(
        self,
        endpoints: list[EndpointSpec],
        existing_scenarios: list[TestScenario],
        memory_context: dict[str, Any],
    ) -> ProviderCallResult:
        """Propose extra high-value exploratory scenarios (never decides pass/fail verdicts)."""

    @abstractmethod
    async def enrich_defect_analysis(
        self,
        endpoint: str,
        method: str,
        category: str,
        expected: str,
        actual: str,
        evidence: list[str],
    ) -> ProviderCallResult:
        """Provide engineering root-cause hypotheses & business impact summaries for confirmed defects."""
