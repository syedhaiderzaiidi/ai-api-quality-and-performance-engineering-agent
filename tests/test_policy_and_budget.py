"""Unit tests for safety policy, secret redaction, budget ledger, and emergency stop."""

from __future__ import annotations

import pytest

from api_qa_agent.core.policy import (
    BudgetExceededError,
    BudgetState,
    CancellationToken,
    EmergencyStopError,
    PolicyViolationError,
    SafetyPolicy,
    SecretRedactor,
)


def test_host_allowlist_blocks_unauthorized_targets() -> None:
    audit: list[tuple[str, str, dict]] = []
    policy = SafetyPolicy(
        allowed_hosts=["localhost", "127.0.0.1"],
        audit_callback=lambda a, o, d: audit.append((a, o, d)),
    )
    policy.check_request("GET", "http://127.0.0.1:8200/health")
    with pytest.raises(PolicyViolationError, match="not in allowed_hosts"):
        policy.check_request("GET", "https://api.production-victim.com/v1/users")
    assert any(o == "blocked" for _, o, _ in audit)


def test_read_only_and_destructive_gates() -> None:
    ro_policy = SafetyPolicy(allowed_hosts=["localhost"], read_only=True)
    ro_policy.check_request("GET", "http://localhost:8200/api/v1/shipments")
    with pytest.raises(PolicyViolationError, match="read_only"):
        ro_policy.check_request("POST", "http://localhost:8200/api/v1/shipments")

    safe_mut_policy = SafetyPolicy(allowed_hosts=["localhost"], read_only=False, allow_destructive=False)
    safe_mut_policy.check_request("POST", "http://localhost:8200/api/v1/shipments")
    with pytest.raises(PolicyViolationError, match="allow_destructive"):
        safe_mut_policy.check_request("DELETE", "http://localhost:8200/api/v1/shipments/SHP-1001")

    approved_policy = SafetyPolicy(allowed_hosts=["localhost"], read_only=False, allow_destructive=True)
    approved_policy.check_request("DELETE", "http://localhost:8200/api/v1/shipments/SHP-1001")


def test_secret_redaction_strips_headers_tokens_and_passwords() -> None:
    redactor = SecretRedactor(explicit_secrets=["SuperSecretPass99"])
    headers = {
        "Authorization": "Bearer sr_USR-1|a@b.test|admin|t1|abcdef1234567890",
        "X-API-Key": "sk-live-1234567890abcdef123456",
        "Accept": "application/json",
    }
    redacted_h = redactor.redact_headers(headers)
    assert redacted_h["Authorization"] == "[REDACTED]"
    assert redacted_h["X-API-Key"] == "[REDACTED]"
    assert redacted_h["Accept"] == "application/json"

    payload = {
        "email": "user@example.com",
        "password": "SuperSecretPass99",
        "nested": {"access_token": "sr_token_value", "note": "leaked SuperSecretPass99 here"},
    }
    redacted_p = redactor.redact_data(payload)
    assert redacted_p["password"] == "[REDACTED]"
    assert redacted_p["nested"]["access_token"] == "[REDACTED]"
    assert "SuperSecretPass99" not in redacted_p["nested"]["note"]


def test_budget_ledger_enforcement_and_settlement() -> None:
    budget = BudgetState(max_requests=2, max_time_seconds=60.0, max_cost_usd=0.05)
    budget.consume_request()
    budget.consume_request()
    with pytest.raises(BudgetExceededError, match="Request budget exceeded"):
        budget.consume_request()

    res_id = budget.reserve_cost(0.03)
    with pytest.raises(BudgetExceededError, match="cost budget exceeded"):
        budget.reserve_cost(0.03)
    budget.settle_cost(res_id, actual_usd=0.01, tokens=1200)
    assert budget.tokens_used == 1200
    assert budget.settled_cost_usd == pytest.approx(0.01)
    assert budget.reserved_cost_usd == pytest.approx(0.0)


def test_emergency_stop_token() -> None:
    token = CancellationToken()
    token.check()
    token.stop("Operator abort")
    assert token.is_stopped
    with pytest.raises(EmergencyStopError, match="Operator abort"):
        token.check()
