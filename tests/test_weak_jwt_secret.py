"""A token signed with a well-known default key lets anyone forge any identity."""

from api_qa_agent.agents.jwt_forge import (
    crack_hs256_secret,
    decode_unverified,
    forge_hs256_jwt,
)
from api_qa_agent.agents.planner import TestPlanningAgent
from api_qa_agent.agents.validator import ValidationAgent
from api_qa_agent.core.models import EndpointSpec, HttpExecutionRecord


def test_a_token_signed_with_a_weak_key_is_cracked():
    token = forge_hs256_jwt({"alg": "HS256", "typ": "JWT"}, {"sub": "name1"}, "random")

    assert crack_hs256_secret(token) == "random"


def test_a_token_signed_with_an_unlisted_key_is_not_cracked():
    token = forge_hs256_jwt({"alg": "HS256", "typ": "JWT"}, {"sub": "name1"}, "a very specific real secret")

    assert crack_hs256_secret(token) is None


def test_decode_unverified_reads_header_and_payload():
    token = forge_hs256_jwt({"alg": "HS256"}, {"sub": "name1", "exp": 1}, "secret")

    header, payload = decode_unverified(token)
    assert header["alg"] == "HS256"
    assert payload["sub"] == "name1"


def test_decode_unverified_rejects_a_malformed_token():
    assert decode_unverified("not-a-jwt") is None


def _record(status):
    return HttpExecutionRecord(
        id="e", run_id="r", scenario_id="s", scenario_name="n",
        method="GET", path="/me", url="http://127.0.0.1/me", status_code=status,
    )


def test_a_confirmed_forgery_is_flagged():
    check = ValidationAgent().validate_weak_jwt_secret(_record(200), cracked_secret="random")

    assert not check.passed
    assert check.severity_hint.value == "critical"


def test_no_cracked_secret_is_not_flagged():
    assert ValidationAgent().validate_weak_jwt_secret(_record(401), cracked_secret=None).passed


def test_scenario_needs_a_role_and_a_me_route():
    endpoints = [EndpointSpec(id="me", method="GET", path="/me", auth_required=True)]

    planned = TestPlanningAgent()._weak_jwt_secret_scenarios(endpoints, ["user_a"])
    assert [s.path for s in planned] == ["/me"]
    assert TestPlanningAgent()._weak_jwt_secret_scenarios(endpoints, []) == []
    assert TestPlanningAgent()._weak_jwt_secret_scenarios([], ["user_a"]) == []
