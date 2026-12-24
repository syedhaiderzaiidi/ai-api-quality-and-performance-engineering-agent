"""Cross-user reads of protected objects are findings; public and unclear ones are not."""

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
    return ValidationAgent().validate_object_ownership(anonymous, other, "theirs", "bob")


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


def test_short_numeric_id_is_not_matched_against_an_unrelated_longer_number():
    # Requesting object "1": the response has no field actually equal to 1, only an
    # unrelated "21" and "100" that happen to contain the digit. A blind substring
    # match on the whole stringified body would wrongly call this "served".
    anonymous, other = _record(401), _record(200, {"id": 21, "total": 100, "owner": "carol"})

    check = ValidationAgent().validate_object_ownership(anonymous, other, "1", "bob")

    assert check.passed


def test_short_numeric_id_is_matched_when_actually_present():
    anonymous, other = _record(401), _record(200, {"id": 1, "secret": "[REDACTED]"})

    check = ValidationAgent().validate_object_ownership(anonymous, other, "1", "bob")

    assert not check.passed


def test_scenario_needs_a_login_protected_route_with_a_listable_collection():
    def ep(path, auth):
        return EndpointSpec(id=path, method="GET", path=path, auth_required=auth)

    endpoints = [ep("/books", False), ep("/books/{book_title}", True), ep("/pets/{pet_id}", True), ep("/open/{id}", False)]
    planned = TestPlanningAgent()._object_ownership_scenarios(endpoints, ["user_a"])

    assert [s.path for s in planned] == ["/books/{book_title}"]
    assert TestPlanningAgent()._object_ownership_scenarios(endpoints, []) == []
