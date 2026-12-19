"""OpenAI provider with strict budget reservation."""

from __future__ import annotations

import json
import os
from typing import Any

from api_qa_agent.core.models import EndpointSpec, ProviderKind, TestScenario
from api_qa_agent.core.policy import BudgetState
from api_qa_agent.providers.base import AIProvider, ProviderCallResult, ProviderUnavailableError


class OpenAIProvider(AIProvider):
    kind = ProviderKind.OPENAI
    is_live = True

    def __init__(self, model_name: str | None = None, budget: BudgetState | None = None) -> None:
        resolved = model_name or os.environ.get("OPENAI_MODEL", "gpt-4o-mini")
        super().__init__(model_name=resolved, budget=budget)
        self._api_key = os.environ.get("OPENAI_API_KEY")

    async def _call_json(self, prompt: str) -> ProviderCallResult:
        if not self._api_key:
            raise ProviderUnavailableError(
                "OPENAI_API_KEY is not configured. Set OPENAI_API_KEY in .env or use provider='deterministic'."
            )
        res_id = self._reserve(est_input_tokens=max(500, len(prompt) // 3), max_output_tokens=800)
        try:
            from openai import AsyncOpenAI

            client = AsyncOpenAI(api_key=self._api_key, max_retries=0)
            resp = await client.chat.completions.create(
                model=self.model_name,
                temperature=0.2,
                max_tokens=800,
                response_format={"type": "json_object"},
                messages=[
                    {"role": "system", "content": "You are a Principal API QA Engineer. Return valid JSON only."},
                    {"role": "user", "content": prompt},
                ],
            )
            in_tok = int(getattr(resp.usage, "prompt_tokens", 0) or 0)
            out_tok = int(getattr(resp.usage, "completion_tokens", 0) or 0)
            cost = self._settle(res_id, in_tok, out_tok)
            content = resp.choices[0].message.content or "{}"
            return ProviderCallResult(data=json.loads(content), input_tokens=in_tok, output_tokens=out_tok, cost_usd=cost)
        except Exception as exc:
            self._release(res_id)
            raise ProviderUnavailableError(f"OpenAI provider call failed: {exc}") from exc

    async def suggest_additional_scenarios(
        self, endpoints: list[EndpointSpec], existing_scenarios: list[TestScenario], memory_context: dict[str, Any]
    ) -> ProviderCallResult:
        ep_brief = [{"method": e.method, "path": e.path, "risk": e.risk_score} for e in endpoints[:20]]
        prompt = (
            "Propose up to 5 additional REST API edge-case scenarios as JSON "
            "{\"scenarios\": [{\"method\": ..., \"path\": ..., \"name\": ..., \"category\": ..., \"body\": null, \"expected_statuses\": [200]}]}.\n"
            f"Endpoints: {json.dumps(ep_brief)}\nMemory: {json.dumps(memory_context)}"
        )
        res = await self._call_json(prompt)
        parsed: list[TestScenario] = []
        for idx, item in enumerate((res.data.get("scenarios", []) if isinstance(res.data, dict) else [])[:5]):
            if isinstance(item, dict) and item.get("method") and item.get("path"):
                parsed.append(
                    TestScenario(
                        id=f"ai_openai_{idx + 1}",
                        endpoint_id=f"{item['method'].upper()}:{item['path']}",
                        method=str(item["method"]).upper(),
                        path=str(item["path"]),
                        name=str(item.get("name", f"OpenAI Probe {idx + 1}")),
                        category=str(item.get("category", "exploratory")),
                        body=item.get("body"),
                        expected_statuses=item.get("expected_statuses", [200, 400, 422]),
                        rationale="Proposed by OpenAI provider",
                    )
                )
        res.data = parsed
        return res

    async def enrich_defect_analysis(
        self, endpoint: str, method: str, category: str, expected: str, actual: str, evidence: list[str]
    ) -> ProviderCallResult:
        prompt = (
            "Return JSON {\"business_impact\": \"...\", \"suggested_investigation\": \"...\"} "
            f"for defect on {method} {endpoint} ({category}). Expected: {expected}. Actual: {actual}."
        )
        return await self._call_json(prompt)
