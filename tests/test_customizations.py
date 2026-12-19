"""Tests for natural-language QA customizations, focus/exclude scoping, assertions, and /api/chat/preview."""

from __future__ import annotations

import httpx
import pytest

from api_qa_agent.agents.customizations import parse_user_instructions
from api_qa_agent.agents.orchestrator import AutonomousAPIOrchestrator
from api_qa_agent.core.models import ProviderKind, RunConfig, TestingMode
from api_qa_agent.core.storage import RunStore
from api_qa_agent.server.app import create_server
from benchmark_api.app import create_app


def test_parse_natural_language_customizations() -> None:
    parsed = parse_user_instructions(
        "Focus on billing and international customs; skip notifications; verify latency stays under 150ms and never returns total_cents <= 0"
    )
    assert "billing" in parsed.focus_paths
    assert "customs" in parsed.focus_paths
    assert "notification" in parsed.exclude_paths
    assert parsed.latency_threshold_ms == 150.0
    assert any(a["field"] == "total_cents" and a["op"] == ">" and a["value"] == 0.0 for a in parsed.custom_assertions)


@pytest.mark.asyncio
async def test_customized_run_scopes_endpoints_and_never_bypasses_safety(tmp_path) -> None:
    seeded_app = create_app("seeded")
    client = httpx.AsyncClient(transport=httpx.ASGITransport(app=seeded_app), base_url="http://127.0.0.1:8200")
    store = RunStore(":memory:")
    try:
        orch = AutonomousAPIOrchestrator(store=store, http_client=client)
        cfg = RunConfig(
            target_base_url="http://127.0.0.1:8200",
            mode=TestingMode.EXPLORATORY,
            provider=ProviderKind.DETERMINISTIC,
            allowed_hosts=["127.0.0.1"],
            max_requests=60,
            rate_limit_rps=200.0,
            custom_instructions="Focus on billing; skip notifications; verify never returns total_cents <= 0",
            custom_headers={"X-Custom-QA-Run": "custom-1"},
            credentials={"dispatcher": {"email": "dispatcher@swiftroute.test", "password": "dispatch123"}},
            run_schemathesis=False,
        )
        summary, _, execs = await orch.run(cfg)
        assert summary.status.value == "completed"
        # Notification endpoints must be excluded
        assert not any("notification" in ex.path for ex in execs)
        # Billing endpoints must be executed with custom header
        billing_execs = [ex for ex in execs if "billing" in ex.path]
        assert len(billing_execs) >= 1
        assert billing_execs[0].sanitized_request_headers.get("X-Custom-QA-Run") == "custom-1"
    finally:
        await client.aclose()
        store.close()

    # Test /api/chat/preview endpoint on Control Plane
    cp_app = create_server(db_path=str(tmp_path / "chat.db"))
    cp_client = httpx.AsyncClient(transport=httpx.ASGITransport(app=cp_app), base_url="http://127.0.0.1:8100")
    try:
        resp = await cp_client.post(
            "/api/chat/preview",
            json={"message": "Read-only check focusing on shipments; latency under 120ms"},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["enforce_read_only"] is True
        assert "shipment" in data["focus_paths"]
        assert data["latency_threshold_ms"] == 120.0
    finally:
        await cp_client.aclose()
