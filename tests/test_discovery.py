"""Unit tests for API Discovery Agent (OpenAPI, Postman, Manual, Malformed specs)."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from api_qa_agent.agents.discovery import APIDiscoveryAgent, DiscoveryError
from benchmark_api.app import create_app


def test_discover_openapi_from_logistics_benchmark_spec() -> None:
    app = create_app("clean")
    spec = app.openapi()
    agent = APIDiscoveryAgent()
    endpoints = agent.parse_openapi(spec)
    paths = {(e.method, e.path) for e in endpoints}
    assert ("POST", "/api/v1/auth/login") in paths
    assert ("POST", "/api/v1/shipments") in paths
    assert ("GET", "/api/v1/tracking/{tracking_number}") in paths
    assert ("POST", "/api/v1/billing/quote") in paths
    assert ("POST", "/api/v1/geofences/check") in paths
    assert ("POST", "/api/v1/shipments/{shipment_id}/pod") in paths
    # Internal telemetry endpoint excluded from functional inventory
    assert not any(e.path.startswith("/_telemetry") for e in endpoints)
    # Tracking response schema properly dereferenced
    tracking_ep = next(e for e in endpoints if e.path == "/api/v1/tracking/{tracking_number}")
    assert "200" in tracking_ep.response_schemas
    assert "current_hub" in tracking_ep.response_schemas["200"].get("properties", {})


def test_discover_postman_collection_and_manual(tmp_path: Path) -> None:
    postman = {
        "info": {"name": "Logistics", "schema": "https://schema.getpostman.com/json/collection/v2.1.0/collection.json"},
        "item": [
            {
                "name": "Shipments",
                "item": [
                    {
                        "name": "Get Shipment",
                        "request": {
                            "method": "GET",
                            "header": [{"key": "Authorization", "value": "Bearer {{token}}"}],
                            "url": {"raw": "{{baseUrl}}/api/v1/shipments/:shipment_id"},
                        },
                    }
                ],
            }
        ],
    }
    pfile = tmp_path / "collection.json"
    pfile.write_text(json.dumps(postman), encoding="utf-8")

    agent = APIDiscoveryAgent()
    pm_eps = agent.parse_postman_file(str(pfile))
    assert len(pm_eps) == 1
    assert pm_eps[0].path == "/api/v1/shipments/{shipment_id}"
    assert pm_eps[0].auth_required is True

    manual_eps = agent.parse_manual_endpoints([{"method": "POST", "path": "/api/v1/custom/check"}])
    assert manual_eps[0].id == "POST:/api/v1/custom/check"


def test_malformed_openapi_raises_discovery_error(tmp_path: Path) -> None:
    bad = tmp_path / "broken.yaml"
    bad.write_text(":::not valid yaml {{{", encoding="utf-8")
    agent = APIDiscoveryAgent()
    with pytest.raises(DiscoveryError):
        agent._load_spec_file(str(bad))

    no_paths = tmp_path / "empty.json"
    no_paths.write_text(json.dumps({"hello": "world"}), encoding="utf-8")
    with pytest.raises(DiscoveryError):
        agent._load_spec_file(str(no_paths))


async def test_discover_falls_back_to_other_common_spec_paths() -> None:
    """A real API that doesn't serve /openapi.json (e.g. a Spring/Springdoc app at
    /v3/api-docs) must still be discovered, not silently produce zero endpoints."""
    spec = {
        "openapi": "3.0.0",
        "info": {"title": "Example", "version": "1.0"},
        "paths": {"/widgets": {"get": {"responses": {"200": {"description": "ok"}}}}},
    }

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v3/api-docs":
            return httpx.Response(200, json=spec)
        return httpx.Response(404)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://example.test")
    agent = APIDiscoveryAgent(http_client=client)
    try:
        endpoints, raw_spec = await agent.discover("http://example.test")
    finally:
        await client.aclose()

    assert raw_spec is not None
    assert ("GET", "/widgets") in {(e.method, e.path) for e in endpoints}
