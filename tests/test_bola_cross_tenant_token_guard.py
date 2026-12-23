"""A BOLA/cross-tenant check must run as the role it was built for, never a substituted identity."""

from __future__ import annotations

import httpx
import pytest

from api_qa_agent.agents.executor import APIExecutionAgent
from api_qa_agent.agents.investigator import DefectInvestigationAgent
from api_qa_agent.agents.orchestrator import AutonomousAPIOrchestrator
from api_qa_agent.agents.validator import ValidationAgent
from api_qa_agent.core.memory import ExecutionMemory
from api_qa_agent.core.models import RunConfig, TestScenario
from api_qa_agent.core.otel import OTelTraceCorrelator
from api_qa_agent.core.policy import (
    BudgetState,
    CancellationToken,
    SafetyPolicy,
    SecretRedactor,
)
from api_qa_agent.core.storage import RunStore
from api_qa_agent.providers.deterministic import DeterministicProvider
from benchmark_api.app import create_app


@pytest.mark.asyncio
async def test_bola_cross_tenant_bails_instead_of_running_under_another_roles_token() -> None:
    app = create_app("seeded")
    client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1:8200")
    try:
        cfg = RunConfig(
            target_base_url="http://127.0.0.1:8200",
            allowed_hosts=["127.0.0.1", "localhost"],
            credentials={"dispatcher": {"email": "dispatcher@swiftroute.test", "password": "dispatch123"}},
        )
        memory = ExecutionMemory()
        executor = APIExecutionAgent(
            run_id="test_bola_guard",
            config=cfg,
            policy=SafetyPolicy(allowed_hosts=cfg.allowed_hosts, rate_limit_rps=200.0),
            budget=BudgetState(max_requests=100),
            redactor=SecretRedactor(),
            memory=memory,
            cancel_token=CancellationToken(),
            correlator=OTelTraceCorrelator("http://127.0.0.1:8200", client=client),
            http_client=client,
        )
        await executor.authenticate_roles()
        assert "dispatcher" in memory.tokens_by_role
        assert "customer_b" not in memory.tokens_by_role  # never configured, never logged in

        orch = AutonomousAPIOrchestrator(store=RunStore(":memory:"))
        sc = TestScenario(
            id="t_bola", endpoint_id="ep1", method="GET", path="/api/v1/shipments/{shipment_id}",
            name="BOLA cross-tenant", category="authorization_bola_bfla", role="customer_b",
            validation_checks=["bola_cross_tenant"],
        )
        executions: list = []
        passed, failed = await orch._execute_scenario(
            sc, None, [], executor,
            ValidationAgent(), DefectInvestigationAgent("test_bola_guard", "local", DeterministicProvider()),
            memory, executions, cfg,
        )

        # No token for the scenario's own role: it must not run at all, let alone under
        # a substituted identity (e.g. "dispatcher", the only other token on hand).
        assert (passed, failed) == (0, 0)
        assert executions == []
    finally:
        await client.aclose()
