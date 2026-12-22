"""A login's failure response must not reveal whether the username exists."""

from api_qa_agent.agents.planner import TestPlanningAgent
from api_qa_agent.agents.validator import ValidationAgent
from api_qa_agent.core.models import EndpointSpec, HttpExecutionRecord


def _record(status, body):
    return HttpExecutionRecord(
        id="e", run_id="r", scenario_id="s", scenario_name="n",
        method="POST", path="/users/v1/login", url="http://127.0.0.1/users/v1/login",
        status_code=status, sanitized_response_body=body,
    )


def test_different_messages_are_flagged():
    wrong_password = _record(200, {"message": "Password is not correct for the given username."})
    unknown_user = _record(200, {"message": "Username does not exist"})

    check = ValidationAgent().validate_credential_enumeration(wrong_password, unknown_user)

    assert not check.passed
    assert check.severity_hint.value == "medium"


def test_identical_generic_messages_are_not_flagged():
    wrong_password = _record(200, {"message": "Username or Password Incorrect!"})
    unknown_user = _record(200, {"message": "Username or Password Incorrect!"})

    assert ValidationAgent().validate_credential_enumeration(wrong_password, unknown_user).passed


def test_different_status_codes_are_flagged():
    assert not ValidationAgent().validate_credential_enumeration(_record(401, {}), _record(404, {})).passed


def test_scenario_needs_a_login_route_and_a_logged_in_role():
    endpoints = [
        EndpointSpec(id="login", method="POST", path="/users/v1/login"),
        EndpointSpec(id="books", method="GET", path="/books/v1"),
    ]

    planned = TestPlanningAgent()._credential_enumeration_scenarios(endpoints, ["user_a"])
    assert [s.path for s in planned] == ["/users/v1/login"]
    assert TestPlanningAgent()._credential_enumeration_scenarios(endpoints, []) == []
    assert TestPlanningAgent()._credential_enumeration_scenarios(endpoints[1:], ["user_a"]) == []
