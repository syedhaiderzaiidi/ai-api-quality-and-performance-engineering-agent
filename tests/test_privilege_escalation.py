"""Self-registration must not grant admin rights via an undocumented field."""

from api_qa_agent.agents.planner import TestPlanningAgent
from api_qa_agent.agents.validator import ValidationAgent
from api_qa_agent.core.models import EndpointSpec, HttpExecutionRecord


def _register_record():
    return HttpExecutionRecord(
        id="e", run_id="r", scenario_id="s", scenario_name="n",
        method="POST", path="/users/v1/register", url="http://127.0.0.1/users/v1/register",
        status_code=200,
    )


def test_admin_rights_granted_is_flagged():
    check = ValidationAgent().validate_privilege_escalation(_register_record(), is_admin=True)

    assert not check.passed
    assert check.severity_hint.value == "critical"


def test_no_admin_rights_is_not_flagged():
    assert ValidationAgent().validate_privilege_escalation(_register_record(), is_admin=False).passed


def _ep(method, path, schema=None):
    return EndpointSpec(id=f"{method} {path}", method=method, path=path, request_schema=schema)


REGISTER_SCHEMA = {"properties": {"username": {"type": "string"}, "password": {"type": "string"}}}


def test_scenario_needs_a_register_route_a_login_route_and_a_me_route():
    endpoints = [
        _ep("POST", "/users/v1/register", REGISTER_SCHEMA),
        _ep("POST", "/users/v1/login"),
        _ep("GET", "/me"),
    ]

    planned = TestPlanningAgent()._privilege_escalation_scenarios(endpoints)
    assert [s.path for s in planned] == ["/users/v1/register"]
    assert planned[0].workflow_steps[0] == {"login_path": "/users/v1/login", "me_path": "/me"}


def test_scenario_skipped_without_a_profile_route():
    endpoints = [_ep("POST", "/users/v1/register", REGISTER_SCHEMA), _ep("POST", "/users/v1/login")]

    assert TestPlanningAgent()._privilege_escalation_scenarios(endpoints) == []
