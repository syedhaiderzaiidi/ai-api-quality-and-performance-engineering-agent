"""Google Gemini + Google ADK multi-agent provider."""

from __future__ import annotations

import json
import os
from typing import Any

from api_qa_agent.core.models import EndpointSpec, ProviderKind, TestScenario
from api_qa_agent.core.policy import BudgetState
from api_qa_agent.providers.base import AIProvider, ProviderCallResult, ProviderUnavailableError


def build_adk_qa_coordinator(model_name: str = "gemini-2.5-flash") -> Any:
    """Construct a Google ADK LlmAgent configured for API exploratory QA planning."""
    from google.adk.agents import LlmAgent

    return LlmAgent(
        name="api_quality_coordinator",
        model=model_name,
        description="Plans risk-based REST API exploratory test hypotheses and root-cause investigations.",
        instruction=(
            "You are a Principal SDET and API Security Specialist. Propose concise, high-impact "
            "REST API test scenarios based strictly on OpenAPI schemas and observed execution memory. "
            "Return strict JSON only. Never assume 200 OK implies correctness. Never invent pass/fail verdicts."
        ),
    )


class GeminiProvider(AIProvider):
    """Live Google Gemini provider backed by google-adk + google-genai with budget reservation."""

    kind = ProviderKind.GEMINI
    is_live = True

    def __init__(self, model_name: str | None = None, budget: BudgetState | None = None) -> None:
        resolved = model_name or os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")
        super().__init__(model_name=resolved, budget=budget)
        self._api_key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")

    def _require_key(self) -> str:
        if not self._api_key:
            raise ProviderUnavailableError(
                "GEMINI_API_KEY is not configured. Set GEMINI_API_KEY in .env or use provider='deterministic' / 'ollama'."
            )
        return self._api_key

    async def _generate_json(self, prompt: str) -> ProviderCallResult:
        api_key = self._require_key()
        res_id = self._reserve(est_input_tokens=max(500, len(prompt) // 3), max_output_tokens=800)
        try:
            from google import genai
            from google.genai import types

            # Instantiate ADK coordinator metadata for multi-agent alignment
            _ = build_adk_qa_coordinator(self.model_name)

            client = genai.Client(api_key=api_key)
            resp = client.models.generate_content(
                model=self.model_name,
                contents=prompt,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    temperature=0.2,
                    max_output_tokens=800,
                ),
            )
            usage = getattr(resp, "usage_metadata", None)
            in_tok = int(getattr(usage, "prompt_token_count", 0) or 0)
            out_tok = int(getattr(usage, "candidates_token_count", 0) or 0)
            cost = self._settle(res_id, in_tok, out_tok)
            text = (resp.text or "{}").strip()
            return ProviderCallResult(data=json.loads(text), input_tokens=in_tok, output_tokens=out_tok, cost_usd=cost)
        except ProviderUnavailableError:
            self._release(res_id)
            raise
        except Exception as exc:
            self._release(res_id)
            raise ProviderUnavailableError(f"Gemini provider call failed: {exc}") from exc

    async def suggest_additional_scenarios(
        self,
        endpoints: list[EndpointSpec],
        existing_scenarios: list[TestScenario],
        memory_context: dict[str, Any],
    ) -> ProviderCallResult:
        ep_brief = [{"method": e.method, "path": e.path, "auth": e.auth_required, "risk": e.risk_score} for e in endpoints[:25]]
        prompt = (
            "Given this REST API endpoint inventory and compact memory, suggest up to 5 additional edge-case "
            "API scenarios as a JSON object {\"scenarios\": [{\"method\": ..., \"path\": ..., \"name\": ..., "
            "\"category\": ..., \"body\": ..., \"query_params\": {}, \"expected_statuses\": [200]}]}.\n"
            f"Endpoints: {json.dumps(ep_brief)}\n"
            f"Already planned count: {len(existing_scenarios)}\n"
            f"Memory: {json.dumps(memory_context)}"
        )
        res = await self._generate_json(prompt)
        raw_list = res.data.get("scenarios", []) if isinstance(res.data, dict) else []
        parsed: list[TestScenario] = []
        for idx, item in enumerate(raw_list[:5]):
            if isinstance(item, dict) and item.get("method") and item.get("path"):
                parsed.append(
                    TestScenario(
                        id=f"ai_gemini_{idx + 1}",
                        endpoint_id=f"{item['method'].upper()}:{item['path']}",
                        method=str(item["method"]).upper(),
                        path=str(item["path"]),
                        name=str(item.get("name", f"AI Exploratory Probe {idx + 1}")),
                        category=str(item.get("category", "exploratory")),
                        priority=2,
                        body=item.get("body"),
                        query_params=item.get("query_params", {}) if isinstance(item.get("query_params"), dict) else {},
                        expected_statuses=item.get("expected_statuses", [200, 400, 422]),
                        rationale="Proposed by Google ADK / Gemini provider",
                    )
                )
        res.data = parsed
        return res

    async def enrich_defect_analysis(
        self,
        endpoint: str,
        method: str,
        category: str,
        expected: str,
        actual: str,
        evidence: list[str],
    ) -> ProviderCallResult:
        prompt = (
            "Return JSON {\"business_impact\": \"...\", \"suggested_investigation\": \"...\"} "
            f"for this verified REST API defect:\nEndpoint: {method} {endpoint}\nCategory: {category}\n"
            f"Expected: {expected}\nActual: {actual}\nEvidence: {json.dumps(evidence[:5])}"
        )
        return await self._generate_json(prompt)
