"""Correct refusals are not defects, and maintenance GETs are never called."""

from api_qa_agent.agents.planner import TestPlanningAgent
from api_qa_agent.core.models import EndpointSpec, TestingMode
from api_qa_agent.core.policy import changes_state_on_get


def _ep(method, path, auth=False, description=""):
    return EndpointSpec(id=f"{method} {path}", method=method, path=path, auth_required=auth, description=description)


def _plan(endpoints, roles=(), **kwargs):
    return TestPlanningAgent().build_plan(endpoints, TestingMode.EXPLORATORY, available_roles=list(roles), **kwargs)


def test_maintenance_routes_are_recognised():
    assert all(changes_state_on_get(p) for p in ("/createdb", "/admin/reset", "/db/seed", "/cache/purge_all"))
    assert not any(changes_state_on_get(p) for p in ("/users", "/reset-password", "/settings", "/initiatives/{id}"))


def test_maintenance_get_is_skipped_unless_named():
    endpoints = [_ep("GET", "/createdb"), _ep("GET", "/books")]

    assert not any(s.path == "/createdb" for s in _plan(endpoints))
    assert any(s.path == "/createdb" for s in _plan(endpoints, focus_paths=["/createdb"]))


def test_anonymous_refusal_on_unknown_id_is_expected():
    plan = _plan([_ep("GET", "/books/{title}", auth=True)])

    negative = next(s for s in plan if s.category == "invalid_identifier")
    assert 401 in negative.expected_statuses


def test_non_admin_refusal_on_admin_route_is_expected():
    endpoints = [_ep("DELETE", "/users/{name}", auth=True, description="Deletes a user (Only Admins)")]

    as_user = _plan(endpoints, ["user_a"], allow_destructive=True)
    as_admin = _plan(endpoints, ["admin"], allow_destructive=True)

    assert 401 in next(s for s in as_user if s.category == "positive").expected_statuses
    assert 401 not in next(s for s in as_admin if s.category == "positive").expected_statuses


def test_tenant_check_is_not_sent_with_a_literal_placeholder():
    plan = _plan([_ep("GET", "/books/{title}", auth=True)], ["user_a"])

    assert not any("bola_cross_tenant" in s.validation_checks for s in plan)
