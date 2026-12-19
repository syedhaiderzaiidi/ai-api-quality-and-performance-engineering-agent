"""Local Ollama provider ($0.00 cost, runs against local Ollama HTTP API)."""

from __future__ import annotations

import json
import os
from typing import Any

import httpx

from api_qa_agent.core.models import EndpointSpec, ProviderKind, TestScenario
from api_qa_agent.core.policy import BudgetState
from api_qa_agent.providers.base import AIProvider, ProviderCallResult, ProviderUnavailableError


class OllamaProvider(AIProvider):
    kind = ProviderKind.OLLAMA
    is_live = True

    def __init__(self, model_name: str | None = None, budget: BudgetState | None = None) -> None:
        resolved = model_name or os.environ.get("OLLAMA_MODEL", "llama3.2")
        super().__init__(model_name=resolved, budget=budget)
        self.base_url = os.environ.get("OLLAMA_BASE_URL", "http://localhost:11434").rstrip("/")

    async def _call_json(self, prompt: str) -> ProviderCallResult:
        try:
            async with httpx.AsyncClient(timeout=20.0) as client:
                resp = await client.post(
                    f"{self.base_url}/api/generate",
                    json={"model": self.model_name, "prompt": prompt, "format": "json", "stream": False},
                )
                if resp.status_code != 200:
                    raise ProviderUnavailableError(f"Ollama returned HTTP {resp.status_code}: {resp.text[:200]}")
                payload = resp.json()
                in_tok = int(payload.get("prompt_eval_count", 0) or 0)
                out_tok = int(payload.get("eval_count", 0) or 0)
                if self.budget:
                    self.budget.tokens_used += in_tok + out_tok
                raw = payload.get("response", "{}")
                return ProviderCallResult(data=json.loads(raw), input_tokens=in_tok, output_tokens=out_tok, cost_usd=0.0)
        except ProviderUnavailableError:
            raise
        except Exception as exc:
            raise ProviderUnavailableError(f"Ollama local server unreachable at {self.base_url}: {exc}") from exc

    async def suggest_additional_scenarios(
        self, endpoints: list[EndpointSpec], existing_scenarios: list[TestScenario], memory_context: dict[str, Any]
    ) -> ProviderCallResult:
        ep_brief = [{"method": e.method, "path": e.path} for e in endpoints[:15]]
        prompt = (
            "Return JSON {\"scenarios\": []} proposing up to 3 REST API edge-case tests for:\n"
            f"{json.dumps(ep_brief)}"
        )
        res = await self._call_json(prompt)
        parsed: list[TestScenario] = []
        for idx, item in enumerate((res.data.get("scenarios", []) if isinstance(res.data, dict) else [])[:3]):
            if isinstance(item, dict) and item.get("method") and item.get("path"):
                parsed.append(
                    TestScenario(
                        id=f"ai_ollama_{idx + 1}",
                        endpoint_id=f"{item['method'].upper()}:{item['path']}",
                        method=str(item["method"]).upper(),
                        path=str(item["path"]),
                        name=str(item.get("name", f"Ollama Probe {idx + 1}")),
                        category=str(item.get("category", "exploratory")),
                        body=item.get("body"),
                        expected_statuses=item.get("expected_statuses", [200, 400, 422]),
                        rationale="Proposed by local Ollama model",
                    )
                )
        res.data = parsed
        return res

    async def enrich_defect_analysis(
        self, endpoint: str, method: str, category: str, expected: str, actual: str, evidence: list[str]
    ) -> ProviderCallResult:
        prompt = (
            "Return JSON {\"business_impact\": \"...\", \"suggested_investigation\": \"...\"} "
            f"for {method} {endpoint} ({category}). Expected: {expected}. Actual: {actual}."
        )
        return await self._call_json(prompt)
