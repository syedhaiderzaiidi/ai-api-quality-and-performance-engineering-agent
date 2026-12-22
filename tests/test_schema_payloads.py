"""Request bodies and path values must come from the target's own spec and responses."""

import json

from api_qa_agent.agents.discovery import APIDiscoveryAgent
from api_qa_agent.agents.orchestrator import AutonomousAPIOrchestrator
from api_qa_agent.agents.planner import synthesize_payload
from api_qa_agent.core.memory import ExecutionMemory
from api_qa_agent.core.models import EndpointSpec, ParameterSpec, TestScenario

PROPS = {"username": {"type": "string", "example": "name1"}, "id": {"type": "integer", "readOnly": True}}


def test_schema_without_required_list_sends_documented_properties():
    assert synthesize_payload({"type": "object", "properties": PROPS}) == {"username": "name1"}


def test_schema_with_required_list_still_sends_only_required():
    schema = {"properties": {"a": {"type": "string"}, "b": {"type": "string"}}, "required": ["a"]}
    assert list(synthesize_payload(schema)) == ["a"]


def test_path_value_prefers_observed_id_then_spec_example():
    memory = ExecutionMemory()
    memory.wanted_keys = {"book_title"}
    ep = EndpointSpec(
        id="get_book",
        method="GET",
        path="/books/{book_title}",
        parameters=[ParameterSpec(name="book_title", location="path", schema_def={"example": "from-spec"})],
    )
    sc = TestScenario(id="s", endpoint_id=ep.id, method="GET", path=ep.path, name="n", category="positive")
    resolve = AutonomousAPIOrchestrator._resolve_path

    assert resolve(None, ep.path, sc, memory, ep) == "/books/from-spec"
    memory.extract_from_response({"Books": [{"book_title": "seen-live"}]})
    assert resolve(None, ep.path, sc, memory, ep) == "/books/seen-live"


async def test_bodiless_success_status_is_kept(tmp_path):
    spec = tmp_path / "openapi.json"
    spec.write_text(
        json.dumps(
            {
                "openapi": "3.0.0",
                "info": {"title": "t", "version": "1"},
                "paths": {"/things": {"put": {"responses": {"204": {"description": "updated", "content": {}}}}}},
            }
        ),
        encoding="utf-8",
    )
    endpoints, _ = await APIDiscoveryAgent().discover(base_url="http://127.0.0.1:1", openapi_file=str(spec))

    assert list(endpoints[0].response_schemas) == ["204"]
