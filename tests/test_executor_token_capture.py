"""Login token capture must not depend on a specific naming convention: many real APIs
return `accessToken` (camelCase) rather than this project's own `access_token` style,
and missing that silently empties every identity-scoped security check downstream."""

from __future__ import annotations

import httpx

from api_qa_agent.agents.executor import APIExecutionAgent
from api_qa_agent.core.memory import ExecutionMemory
from api_qa_agent.core.models import RunConfig
from api_qa_agent.core.otel import OTelTraceCorrelator
from api_qa_agent.core.policy import (
    BudgetState,
    CancellationToken,
    SafetyPolicy,
    SecretRedactor,
)


async def test_authenticate_roles_captures_camelcase_access_token() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"accessToken": "camel-token-123", "refreshToken": "r1"})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://127.0.0.1:9")
    try:
        cfg = RunConfig(
            target_base_url="http://127.0.0.1:9",
            allowed_hosts=["127.0.0.1", "localhost"],
            credentials={"customer": {"email": "a@example.test", "password": "pw"}},
        )
        memory = ExecutionMemory()
        executor = APIExecutionAgent(
            run_id="test_camel_token",
            config=cfg,
            policy=SafetyPolicy(allowed_hosts=cfg.allowed_hosts, rate_limit_rps=200.0),
            budget=BudgetState(max_requests=10),
            redactor=SecretRedactor(),
            memory=memory,
            cancel_token=CancellationToken(),
            correlator=OTelTraceCorrelator("http://127.0.0.1:9", client=client),
            http_client=client,
        )
        await executor.authenticate_roles()
        assert memory.tokens_by_role.get("customer") == "camel-token-123"
    finally:
        await client.aclose()
