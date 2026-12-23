"""Phase 4 tests: PerformanceEngine (k6), MigrationParityComparator (oasdiff), and BenchmarkEvaluator."""

from __future__ import annotations

import httpx
import pytest

from api_qa_agent.agents.orchestrator import AutonomousAPIOrchestrator
from api_qa_agent.core.models import PerformanceThreshold, ProviderKind, RunConfig, TestingMode
from api_qa_agent.core.policy import SafetyPolicy
from api_qa_agent.core.storage import RunStore
from api_qa_agent.migration.comparator import MigrationParityComparator, find_oasdiff_binary
from api_qa_agent.performance.k6_runner import PerformanceEngine, find_k6_binary, generate_k6_script
from benchmark_api.app import create_app
from evaluator.scorer import BenchmarkEvaluator


def test_k6_script_generation_profiles() -> None:
    thr = PerformanceThreshold(max_p95_ms=150.0, max_p99_ms=300.0, max_error_rate=0.01)
    for prof in ("baseline", "load", "stress", "spike", "endurance"):
        script = generate_k6_script("http://127.0.0.1:8200/api/v1/routes", "GET", prof, 5, 4, thr)
        assert "import http from 'k6/http';" in script
        assert "http_req_duration" in script
        assert "p(95)<150.0" in script


@pytest.mark.asyncio
async def test_migration_comparator_detects_oasdiff_breaking_and_runtime_parity() -> None:
    v1_app = create_app("legacy_v1")
    v2_app = create_app("v2_migration")
    c1 = httpx.AsyncClient(transport=httpx.ASGITransport(app=v1_app), base_url="http://127.0.0.1:8212")
    c2 = httpx.AsyncClient(transport=httpx.ASGITransport(app=v2_app), base_url="http://127.0.0.1:8213")
    try:
        tok1 = (await c1.post("/api/v1/auth/login", json={"email": "dispatcher@swiftroute.test", "password": "dispatch123"})).json()["access_token"]
        tok2 = (await c2.post("/api/v1/auth/login", json={"email": "dispatcher@swiftroute.test", "password": "dispatch123"})).json()["access_token"]

        policy = SafetyPolicy(allowed_hosts=["127.0.0.1", "localhost"])
        comp = MigrationParityComparator(policy)
        res = await comp.compare(
            run_id="run_mig_test",
            legacy_base_url="http://127.0.0.1:8212",
            replacement_base_url="http://127.0.0.1:8213",
            requests_to_compare=[
                {"method": "GET", "path": "/api/v1/shipments/SHP-1001"},
                {
                    "method": "POST",
                    "path": "/api/v1/international/customs",
                    "body": {"shipment_id": "SHP-1005", "hs_code": "847130", "declared_value_cents": 50000, "destination_country": "GB"},
                },
            ],
            auth_headers_legacy={"Authorization": f"Bearer {tok1}"},
            auth_headers_replacement={"Authorization": f"Bearer {tok2}"},
            legacy_client=c1,
            replacement_client=c2,
        )
        if find_oasdiff_binary():
            assert res.spec_diff_engine == "oasdiff"
        assert len(res.breaking_changes) >= 1, "Expected /api/v1/drivers removal to be flagged as breaking change"
        # Shipments GET should match parity; customs POST should detect parity drift!
        shp_item = next(i for i in res.runtime_comparisons if "shipments" in i.endpoint)
        cus_item = next(i for i in res.runtime_comparisons if "customs" in i.endpoint)
        assert shp_item.payload_match and shp_item.status_match
        assert not cus_item.payload_match and not cus_item.status_match
        assert any("customs_duty_cents" in d or "HTTP status mismatch" in d for d in cus_item.differences)
    finally:
        await c1.aclose()
        await c2.aclose()


@pytest.mark.asyncio
async def test_migration_comparator_does_not_flag_the_services_own_version_string() -> None:
    """A /health-style endpoint that legitimately reports its own version must not look like a parity break."""
    v1_app = create_app("legacy_v1")
    v2_app = create_app("v2_migration")
    c1 = httpx.AsyncClient(transport=httpx.ASGITransport(app=v1_app), base_url="http://127.0.0.1:8212")
    c2 = httpx.AsyncClient(transport=httpx.ASGITransport(app=v2_app), base_url="http://127.0.0.1:8213")
    try:
        policy = SafetyPolicy(allowed_hosts=["127.0.0.1", "localhost"])
        comp = MigrationParityComparator(policy)
        res = await comp.compare(
            run_id="run_mig_health_test",
            legacy_base_url="http://127.0.0.1:8212",
            replacement_base_url="http://127.0.0.1:8213",
            requests_to_compare=[{"method": "GET", "path": "/health"}],
            legacy_client=c1,
            replacement_client=c2,
        )
        health_item = res.runtime_comparisons[0]
        assert health_item.payload_match and health_item.status_match
    finally:
        await c1.aclose()
        await c2.aclose()


@pytest.mark.asyncio
async def test_independent_evaluator_achieves_target_detection_and_precision() -> None:
    seeded_app = create_app("seeded")
    client = httpx.AsyncClient(transport=httpx.ASGITransport(app=seeded_app), base_url="http://127.0.0.1:8200")
    store = RunStore(":memory:")
    try:
        orch = AutonomousAPIOrchestrator(store=store, http_client=client)
        cfg = RunConfig(
            target_base_url="http://127.0.0.1:8200",
            mode=TestingMode.EXPLORATORY,
            provider=ProviderKind.DETERMINISTIC,
            allowed_hosts=["127.0.0.1", "localhost"],
            max_requests=220,
            rate_limit_rps=250.0,
            credentials={
                "dispatcher": {"email": "dispatcher@swiftroute.test", "password": "dispatch123"},
                "customer_a": {"email": "customer_a@acme.test", "password": "acme123"},
            },
            run_schemathesis=False,
        )
        summary, findings, execs = await orch.run(cfg)
        eps = store.get_endpoints(summary.run_id)
        evaluator = BenchmarkEvaluator()
        card = evaluator.score_run(summary, findings, eps, execs, target_profile="seeded")

        assert card.seeded_total == 15
        assert card.detection_rate >= 80.0, f"Detection rate {card.detection_rate}% < 80% (missed: {card.missed_defect_ids})"
        assert card.precision >= 0.90, f"Precision {card.precision} < 0.90 (FP={card.false_positives})"
        assert card.false_positives == 0
    finally:
        await client.aclose()
        store.close()
