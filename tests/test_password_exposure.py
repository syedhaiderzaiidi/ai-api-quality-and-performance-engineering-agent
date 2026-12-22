"""Passwords in a response body are a defect, and their values must never reach the report."""

from api_qa_agent.agents.validator import ValidationAgent
from api_qa_agent.core.models import HttpExecutionRecord
from api_qa_agent.core.policy import SecretRedactor


def _check(body, status=200):
    record = HttpExecutionRecord(
        id="e",
        run_id="r",
        scenario_id="s",
        scenario_name="n",
        method="GET",
        path="/users/_debug",
        url="http://127.0.0.1/users/_debug",
        status_code=status,
        sanitized_response_body=SecretRedactor().redact_data(body),
    )
    return ValidationAgent().validate_password_exposure(record)


def test_password_in_nested_list_is_flagged_without_its_value():
    check = _check({"users": [{"username": "a", "password": "hunter2-value"}]})

    assert check is not None and not check.passed
    assert "users[].password" in check.actual
    assert "hunter2-value" not in check.model_dump_json()


def test_password_hash_is_redacted_and_flagged():
    body = {"password_hash": "$2b$12$abcdefgh"}

    assert SecretRedactor().redact_data(body) == {"password_hash": "[REDACTED]"}
    assert _check(body) is not None


def test_empty_values_tokens_and_errors_are_not_flagged():
    assert _check({"password": None, "passwd": ""}) is None
    assert _check({"access_token": "abc.def.ghi", "password_reset_required": True}) is None
    assert _check({"password": "too short"}, status=400) is None
