"""One logged-in user must not be able to set a different user's password."""

from api_qa_agent.agents.planner import TestPlanningAgent
from api_qa_agent.agents.validator import ValidationAgent
from api_qa_agent.core.models import EndpointSpec, HttpExecutionRecord


def _record(status):
    return HttpExecutionRecord(
        id="e", run_id="r", scenario_id="s", scenario_name="n",
        method="PUT", path="/users/v1/name2/password", url="http://127.0.0.1/users/v1/name2/password",
        status_code=status,
    )


def test_a_confirmed_takeover_is_flagged():
    check = ValidationAgent().validate_cross_user_password_change(_record(204), confirmed=True, other_identity="name2")

    assert not check.passed
    assert check.severity_hint.value == "critical"


def test_an_unconfirmed_change_is_not_flagged():
    assert ValidationAgent().validate_cross_user_password_change(_record(204), confirmed=False, other_identity="name2").passed


def _ep(method, path, auth=True):
    return EndpointSpec(id=f"{method} {path}", method=method, path=path, auth_required=auth)


def test_scenario_needs_two_roles_a_login_route_and_a_password_route():
    endpoints = [_ep("PUT", "/users/v1/{username}/password"), _ep("POST", "/users/v1/login", auth=False)]

    planned = TestPlanningAgent()._cross_user_password_change_scenarios(endpoints, ["user_a", "user_b"])
    assert [s.path for s in planned] == ["/users/v1/{username}/password"]
    assert planned[0].workflow_steps[0] == {
        "other_role": "user_b", "login_path": "/users/v1/login", "path_param": "username",
    }
    assert TestPlanningAgent()._cross_user_password_change_scenarios(endpoints, ["user_a"]) == []


def test_scenario_skipped_without_a_login_route():
    endpoints = [_ep("PUT", "/users/v1/{username}/password")]

    assert TestPlanningAgent()._cross_user_password_change_scenarios(endpoints, ["user_a", "user_b"]) == []


def test_unrelated_put_routes_are_not_matched():
    endpoints = [_ep("PUT", "/users/v1/{username}/email"), _ep("POST", "/users/v1/login", auth=False)]

    assert TestPlanningAgent()._cross_user_password_change_scenarios(endpoints, ["user_a", "user_b"]) == []
