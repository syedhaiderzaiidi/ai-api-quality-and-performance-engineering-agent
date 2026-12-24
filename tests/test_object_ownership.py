"""Cross-user reads of protected objects are findings; public and unclear ones are not."""

import pytest

from api_qa_agent.agents.ownership import foreign_object, identity_from
from api_qa_agent.agents.planner import TestPlanningAgent
from api_qa_agent.agents.validator import ValidationAgent
from api_qa_agent.core.models import EndpointSpec, HttpExecutionRecord

LISTING = {"Books": [{"book_title": "mine", "user": "alice"}, {"book_title": "theirs", "user": "bob"}]}


def _record(status, body=None):
    return HttpExecutionRecord(
        id="e",
        run_id="r",
        scenario_id="s",
        scenario_name="n",
        method="GET",
        path="/books/theirs",
        url="http://127.0.0.1/books/theirs",
        status_code=status,
        sanitized_response_body=body,
    )


def _check(anonymous, other):
    return ValidationAgent().validate_object_ownership(anonymous, other, "book_title", "theirs", "bob")


def test_picks_an_object_owned_by_someone_else():
    identity, is_admin = identity_from({"data": {"username": "alice", "admin": False}}, "opaque")

    assert not is_admin
    assert foreign_object(LISTING, "book_title", identity) == ("theirs", "bob")


def test_numeric_owner_is_not_compared_with_a_username():
    listing = [{"id": "o1", "user_id": 7}]

    assert foreign_object(listing, "order_id", {"username": "alice"}) is None
    assert foreign_object(listing, "order_id", {"id": "7"}) is None
    assert foreign_object(listing, "order_id", {"id": "8"}) == ("o1", "7")


def test_private_object_served_to_another_user_is_flagged():
    check = _check(_record(401), _record(200, {"book_title": "theirs", "secret": "[REDACTED]", "owner": "bob"}))

    assert not check.passed
    assert check.severity_hint.value == "critical"


def test_refusals_and_public_objects_are_not_flagged():
    served = _record(200, {"book_title": "theirs"})

    assert _check(_record(401), _record(404)).passed
    assert _check(_record(200), served).passed


@pytest.mark.parametrize(
    "body",
    [
        {"id": 21, "total": 100, "owner": "carol"},
        {"items": [], "page": 1, "quantity": 1},
        {"id": 21, "owner": "carol", "category": {"id": 1}},
        {"message": "order 1 belongs to bob"},
    ],
)
def test_unrelated_values_equal_to_the_id_are_not_the_object(body):
    assert ValidationAgent().validate_object_ownership(_record(401), _record(200, body), "order_id", "1", "bob").passed


@pytest.mark.parametrize(
    "body",
    [
        {"id": 1, "total": 5},
        {"order_id": "1"},
        {"data": {"id": 1}},
        [{"id": 1}],
        {"total": 5, "owner": "bob"},
        {"id": "request-9", "data": {"id": 1, "owner": "bob"}},
    ],
)
def test_the_requested_object_is_recognised_in_common_shapes(body):
    assert not ValidationAgent().validate_object_ownership(_record(401), _record(200, body), "order_id", "1", "bob").passed


def test_scenario_needs_a_login_protected_route_with_a_listable_collection():
    def ep(path, auth):
        return EndpointSpec(id=path, method="GET", path=path, auth_required=auth)

    endpoints = [ep("/books", False), ep("/books/{book_title}", True), ep("/pets/{pet_id}", True), ep("/open/{id}", False)]
    planned = TestPlanningAgent()._object_ownership_scenarios(endpoints, ["user_a"])

    assert [s.path for s in planned] == ["/books/{book_title}"]
    assert TestPlanningAgent()._object_ownership_scenarios(endpoints, []) == []
