"""Phase 3 tests: autonomous orchestrator, seeded vs clean, provider fallback, ADK init, deduplication."""

from __future__ import annotations

import httpx
import pytest

from api_qa_agent.agents.investigator import DefectInvestigationAgent
from api_qa_agent.agents.orchestrator import AutonomousAPIOrchestrator
from api_qa_agent.core.models import (
    Classification,
    EvidenceStrength,
    ExpectationSource,
    HttpExecutionRecord,
    ProviderKind,
    RunConfig,
    RunStatus,
    Severity,
    TestingMode,
    ValidationCheckResult,
)
from api_qa_agent.core.storage import RunStore
from api_qa_agent.providers.deterministic import DeterministicProvider
from api_qa_agent.providers.gemini import build_adk_qa_coordinator
from benchmark_api.app import create_app


def _benchmark_config(provider: ProviderKind = ProviderKind.DETERMINISTIC) -> RunConfig:
    return RunConfig(
        target_base_url="http://127.0.0.1:8200",
        mode=TestingMode.EXPLORATORY,
        provider=provider,
        allowed_hosts=["127.0.0.1", "localhost"],
        max_requests=200,
        rate_limit_rps=200.0,
        credentials={
            "dispatcher": {"email": "dispatcher@swiftroute.test", "password": "dispatch123"},
            "customer_a": {"email": "customer_a@acme.test", "password": "acme123"},
        },
        run_schemathesis=False,
    )


@pytest.mark.asyncio
async def test_autonomous_agent_seeded_vs_clean_zero_false_positives() -> None:
    # 1. Seeded API run
    seeded_app = create_app("seeded")
    seeded_client = httpx.AsyncClient(transport=httpx.ASGITransport(app=seeded_app), base_url="http://127.0.0.1:8200")
    store = RunStore(":memory:")
    try:
        orch = AutonomousAPIOrchestrator(store=store, http_client=seeded_client)
        summary, findings, _ = await orch.run(_benchmark_config())
        assert summary.status == RunStatus.COMPLETED
        assert summary.endpoints_discovered >= 15
        confirmed = [f for f in findings if f.classification == Classification.CONFIRMED]
        categories = {f.category for f in confirmed}
        # Must detect at least 12 distinct confirmed enterprise defect categories on seeded API
        assert len(confirmed) >= 12, f"Expected >=12 confirmed defects, got {len(confirmed)}: {categories}"
    finally:
        await seeded_client.aclose()

    # 2. Clean API run — must produce ZERO false positives!
    clean_app = create_app("clean")
    clean_client = httpx.AsyncClient(transport=httpx.ASGITransport(app=clean_app), base_url="http://127.0.0.1:8200")
    try:
        orch_clean = AutonomousAPIOrchestrator(store=store, http_client=clean_client)
        clean_summary, clean_findings, _ = await orch_clean.run(_benchmark_config())
        assert clean_summary.status == RunStatus.COMPLETED
        assert len(clean_findings) == 0, f"False positives on clean API: {[(f.title, f.actual_result) for f in clean_findings]}"
    finally:
        await clean_client.aclose()
        store.close()


@pytest.mark.asyncio
async def test_provider_unavailable_graceful_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    app = create_app("clean")
    client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:8200")
    store = RunStore(":memory:")
    events: list[dict] = []
    try:
        orch = AutonomousAPIOrchestrator(store=store, http_client=client, on_event=lambda e: events.append(e))
        cfg = _benchmark_config(provider=ProviderKind.GEMINI)
        cfg.mode = TestingMode.SMOKE
        summary, findings, _ = await orch.run(cfg)
        assert summary.status == RunStatus.COMPLETED
        assert len(findings) == 0
        assert any(e["type"] == "warning" for e in events)
    finally:
        await client.aclose()
        store.close()


@pytest.mark.asyncio
async def test_defect_deduplication_and_adk_coordinator() -> None:
    adk_agent = build_adk_qa_coordinator("gemini-2.5-flash")
    assert adk_agent.name == "api_quality_coordinator"

    inv = DefectInvestigationAgent("run_dedupe", "local", DeterministicProvider())
    rec1 = HttpExecutionRecord(id="e1", run_id="run_dedupe", scenario_id="s1", method="GET", path="/api/v1/tracking/SR10000001", url="http://localhost/api/v1/tracking/SR10000001", status_code=200)
    rec2 = HttpExecutionRecord(id="e2", run_id="run_dedupe", scenario_id="s2", method="GET", path="/api/v1/tracking/SR99999999", url="http://localhost/api/v1/tracking/SR99999999", status_code=200)
    chk = ValidationCheckResult(
        check_name="response_schema_contract",
        passed=False,
        evidence_strength=EvidenceStrength.STRONG,
        expectation_source=ExpectationSource.EXPLICIT_SPEC,
        expected="Schema valid",
        actual="weight_kg is string",
        category="schema_mismatch",
        severity_hint=Severity.HIGH,
    )
    f1 = await inv.investigate_failure(rec1, chk)
    f2 = await inv.investigate_failure(rec2, chk)
    assert f1.defect_id == f2.defect_id
    assert len(inv.findings) == 1
    assert inv.findings[0].occurrences == 2
