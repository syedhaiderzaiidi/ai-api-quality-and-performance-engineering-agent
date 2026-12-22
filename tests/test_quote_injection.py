"""A quote that breaks the server is a finding; ordinary rejections are not."""

from api_qa_agent.agents.planner import TestPlanningAgent
from api_qa_agent.agents.validator import ValidationAgent
from api_qa_agent.core.models import EndpointSpec, HttpExecutionRecord, ParameterSpec


def _record(status, body=None):
    return HttpExecutionRecord(
        id="e",
        run_id="r",
        scenario_id="s",
        scenario_name="n",
        method="GET",
        path="/users/a",
        url="http://127.0.0.1/users/a",
        status_code=status,
        sanitized_response_body=body,
    )


def _check(control, probe):
    return ValidationAgent().validate_quote_injection(control, probe, "username")


def test_server_error_only_with_quote_is_flagged():
    assert not _check(_record(200), _record(500)).passed


def test_database_message_is_stronger_evidence_than_a_bare_500():
    leaked = _check(_record(200), _record(500, "(sqlite3.OperationalError) near \"'\""))

    assert not leaked.passed
    assert leaked.severity_hint.value == "critical"


def test_rejections_and_already_broken_routes_are_not_flagged():
    assert _check(_record(200), _record(404)).passed
    assert _check(_record(200), _record(400, "Invalid token")).passed
    assert _check(_record(500), _record(500)).passed


def test_probes_cover_text_parameters_on_get_routes_only():
    params = [
        ParameterSpec(name="username", location="path", schema_def={"type": "string"}),
        ParameterSpec(name="limit", location="query", schema_def={"type": "integer"}),
        ParameterSpec(name="x-trace", location="header", schema_def={"type": "string"}),
    ]
    endpoints = [
        EndpointSpec(id=m, method=m, path="/users/{username}", parameters=params) for m in ("GET", "DELETE")
    ]
    probes = TestPlanningAgent()._quote_injection_scenarios(endpoints)

    assert [(s.method, s.workflow_steps[0]["param"]) for s in probes] == [("GET", "username")]
