"""Phase 7 QA Resilience Tests: budget caps, emergency stop, provider failures, unreachable targets."""

from __future__ import annotations

import httpx
import pytest

from api_qa_agent.agents.orchestrator import AutonomousAPIOrchestrator
from api_qa_agent.core.models import ProviderKind, RunConfig, RunStatus, TestingMode
from api_qa_agent.core.policy import CancellationToken
from api_qa_agent.core.storage import RunStore
from api_qa_agent.providers.base import ProviderUnavailableError
from api_qa_agent.providers.factory import create_provider
from benchmark_api.app import create_app


@pytest.mark.asyncio
async def test_budget_enforcement_halts_run_gracefully() -> None:
    app = create_app("seeded")
    client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:8200")
    store = RunStore(":memory:")
    try:
        orch = AutonomousAPIOrchestrator(store=store, http_client=client)
        cfg = RunConfig(
            target_base_url="http://127.0.0.1:8200",
            mode=TestingMode.EXPLORATORY,
            provider=ProviderKind.DETERMINISTIC,
            allowed_hosts=["127.0.0.1"],
            max_requests=4,
            rate_limit_rps=200.0,
            run_schemathesis=False,
        )
        summary, _, _ = await orch.run(cfg)
        assert summary.status == RunStatus.COMPLETED
        assert summary.total_requests <= 4
        assert summary.error_message and "budget" in summary.error_message.lower()
    finally:
        await client.aclose()
        store.close()


@pytest.mark.asyncio
async def test_emergency_stop_halts_run_cleanly() -> None:
    app = create_app("clean")
    client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:8200")
    store = RunStore(":memory:")
    cancel = CancellationToken()

    def _stop_on_first_scenario(ev: dict) -> None:
        if ev.get("type") == "scenario_start":
            cancel.stop("QA emergency stop test")

    try:
        orch = AutonomousAPIOrchestrator(store=store, http_client=client, on_event=_stop_on_first_scenario)
        cfg = RunConfig(
            target_base_url="http://127.0.0.1:8200",
            mode=TestingMode.EXPLORATORY,
            provider=ProviderKind.DETERMINISTIC,
            allowed_hosts=["127.0.0.1"],
            max_requests=100,
            run_schemathesis=False,
        )
        summary, _, _ = await orch.run(cfg, cancel_token=cancel)
        assert summary.status == RunStatus.STOPPED
        assert summary.error_message and "emergency stop" in summary.error_message.lower()
    finally:
        await client.aclose()
        store.close()


@pytest.mark.asyncio
async def test_all_live_providers_fail_cleanly_without_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    for var in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "ANTHROPIC_API_KEY", "OPENAI_API_KEY"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://127.0.0.1:19999")

    for kind in (ProviderKind.GEMINI, ProviderKind.ANTHROPIC, ProviderKind.OPENAI, ProviderKind.OLLAMA):
        prov = create_provider(kind)
        with pytest.raises(ProviderUnavailableError):
            await prov.suggest_additional_scenarios([], [], {})


@pytest.mark.asyncio
async def test_host_allowlist_violation_fails_run_safely() -> None:
    store = RunStore(":memory:")
    try:
        orch = AutonomousAPIOrchestrator(store=store)
        cfg = RunConfig(
            target_base_url="https://unauthorized-host.example.com",
            openapi_url="https://unauthorized-host.example.com/openapi.json",
            allowed_hosts=["127.0.0.1", "localhost"],
            run_schemathesis=False,
        )
        summary, findings, _ = await orch.run(cfg)
        assert summary.status == RunStatus.FAILED
        assert summary.error_message and "not in allowed_hosts" in summary.error_message
        assert len(findings) == 0
    finally:
        store.close()
