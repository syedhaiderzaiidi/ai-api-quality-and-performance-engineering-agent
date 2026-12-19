"""Provider factory for seamless model switching without touching core engine code."""

from __future__ import annotations

from api_qa_agent.core.models import ProviderKind
from api_qa_agent.core.policy import BudgetState
from api_qa_agent.providers.anthropic_provider import AnthropicProvider
from api_qa_agent.providers.base import AIProvider
from api_qa_agent.providers.deterministic import DeterministicProvider
from api_qa_agent.providers.gemini import GeminiProvider
from api_qa_agent.providers.ollama import OllamaProvider
from api_qa_agent.providers.openai_provider import OpenAIProvider


def create_provider(
    kind: ProviderKind | str,
    model_name: str | None = None,
    budget: BudgetState | None = None,
) -> AIProvider:
    if isinstance(kind, str):
        kind = ProviderKind(kind.lower())
    if kind == ProviderKind.DETERMINISTIC:
        return DeterministicProvider(budget=budget)
    if kind == ProviderKind.GEMINI:
        return GeminiProvider(model_name=model_name, budget=budget)
    if kind == ProviderKind.ANTHROPIC:
        return AnthropicProvider(model_name=model_name, budget=budget)
    if kind == ProviderKind.OPENAI:
        return OpenAIProvider(model_name=model_name, budget=budget)
    if kind == ProviderKind.OLLAMA:
        return OllamaProvider(model_name=model_name, budget=budget)
    raise ValueError(f"Unsupported provider kind: {kind}")
