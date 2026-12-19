"""Integration tests verifying Logistics Benchmark API (clean vs seeded) and deterministic validators."""

from __future__ import annotations

import httpx
import pytest

from api_qa_agent.agents.discovery import APIDiscoveryAgent
from api_qa_agent.agents.executor import APIExecutionAgent
from api_qa_agent.agents.validator import ValidationAgent
from api_qa_agent.core.memory import ExecutionMemory
from api_qa_agent.core.models import RunConfig
from api_qa_agent.core.otel import OTelTraceCorrelator
from api_qa_agent.core.policy import BudgetState, CancellationToken, SafetyPolicy, SecretRedactor
from benchmark_api.app import create_app


async def _make_client_and_exec(mode: str) -> tuple[httpx.AsyncClient, APIExecutionAgent, dict]:
    app = create_app(mode)
    transport = httpx.ASGITransport(app=app)
    client = httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1:8200")
    cfg = RunConfig(
        target_base_url="http://127.0.0.1:8200",
        allowed_hosts=["127.0.0.1", "localhost"],
        credentials={
            "dispatcher": {"email": "dispatcher@swiftroute.test", "password": "dispatch123"},
            "customer_a": {"email": "customer_a@acme.test", "password": "acme123"},
        },
    )
    policy = SafetyPolicy(allowed_hosts=cfg.allowed_hosts, rate_limit_rps=200.0)
    budget = BudgetState(max_requests=100)
    redactor = SecretRedactor()
    memory = ExecutionMemory()
    cancel = CancellationToken()
    correlator = OTelTraceCorrelator("http://127.0.0.1:8200", client=client)
    executor = APIExecutionAgent(
        run_id=f"test_{mode}",
        config=cfg,
        policy=policy,
        budget=budget,
        redactor=redactor,
        memory=memory,
        cancel_token=cancel,
        correlator=correlator,
        http_client=client,
    )
    await executor.authenticate_roles()
    return client, executor, app.openapi()


@pytest.mark.asyncio
async def test_validators_catch_seeded_defects_and_pass_on_clean_api() -> None:
    validator = ValidationAgent()
    discovery = APIDiscoveryAgent()

    # 1. Seeded API: verify validators detect billing, geofence, schema, timezone, and OTel downstream failures
    s_client, s_exec, s_spec = await _make_client_and_exec("seeded")
    try:
        eps = {e.id: e for e in discovery.parse_openapi(s_spec)}

        # Tracking -> DEF-01 (timezone) & DEF-14 (schema mismatch)
        tr = await s_exec.execute_request("t1", "Track", "GET", "/api/v1/tracking/SR10000001")
        schema_res = validator.validate_response_schema(tr, eps["GET:/api/v1/tracking/{tracking_number}"])
        assert schema_res is not None and not schema_res.passed
        tz_res = validator.validate_timestamps_utc_and_order(tr)
        assert any(not r.passed for r in tz_res)

        # Billing -> DEF-05
        bill = await s_exec.execute_request(
            "b1", "Quote", "POST", "/api/v1/billing/quote",
            body={"weight_kg": 10.0, "origin_country": "US", "destination_country": "GB", "service_level": "EXPRESS"},
        )
        bill_res = validator.validate_billing_arithmetic(bill)
        assert bill_res is not None and not bill_res.passed

        # Geofence -> DEF-06
        geo = await s_exec.execute_request(
            "g1", "Geofence", "POST", "/api/v1/geofences/check",
            body={"hub_code": "HUB-NYC", "latitude": 34.0522, "longitude": -118.2437},
        )
        geo_res = validator.validate_geofence_invariant(geo)
        assert geo_res is not None and not geo_res.passed

        # Notification dispatch -> DEF-04 (200 OK with OTel ERROR span + missing downstream record)
        ntf = await s_exec.execute_request(
            "n1", "Notify", "POST", "/api/v1/notifications/dispatch",
            body={"shipment_id": "SHP-1001", "channel": "EMAIL", "recipient": "a@acme.test", "message": "Delivered"},
        )
        assert ntf.status_code == 200
        otel_res = validator.validate_otel_downstream(ntf)
        assert otel_res is not None and not otel_res.passed
    finally:
        await s_client.aclose()

    # 2. Clean API: exact same checks must ALL pass (zero false positives)
    c_client, c_exec, c_spec = await _make_client_and_exec("clean")
    try:
        eps = {e.id: e for e in discovery.parse_openapi(c_spec)}

        tr = await c_exec.execute_request("t1", "Track", "GET", "/api/v1/tracking/SR10000001")
        schema_res = validator.validate_response_schema(tr, eps["GET:/api/v1/tracking/{tracking_number}"])
        assert schema_res is not None and schema_res.passed
        tz_res = validator.validate_timestamps_utc_and_order(tr)
        assert all(r.passed for r in tz_res)

        bill = await c_exec.execute_request(
            "b1", "Quote", "POST", "/api/v1/billing/quote",
            body={"weight_kg": 10.0, "origin_country": "US", "destination_country": "GB", "service_level": "EXPRESS"},
        )
        bill_res = validator.validate_billing_arithmetic(bill)
        assert bill_res is not None and bill_res.passed

        geo = await c_exec.execute_request(
            "g1", "Geofence", "POST", "/api/v1/geofences/check",
            body={"hub_code": "HUB-NYC", "latitude": 34.0522, "longitude": -118.2437},
        )
        geo_res = validator.validate_geofence_invariant(geo)
        assert geo_res is not None and geo_res.passed

        ntf = await c_exec.execute_request(
            "n1", "Notify", "POST", "/api/v1/notifications/dispatch",
            body={"shipment_id": "SHP-1001", "channel": "EMAIL", "recipient": "a@acme.test", "message": "Delivered"},
        )
        otel_res = validator.validate_otel_downstream(ntf)
        assert otel_res is not None and otel_res.passed
    finally:
        await c_client.aclose()
