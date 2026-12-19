"""Blind read-only external validation across 5 authorized public testing & open REST APIs.

Strictly read-only (read_only=True, allow_destructive=False, low rate limit, small request caps).
Never performs load/stress testing against third-party hosts.
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from api_qa_agent.agents.orchestrator import AutonomousAPIOrchestrator
from api_qa_agent.core.models import ProviderKind, RunConfig, TestingMode
from api_qa_agent.core.storage import RunStore

TARGETS = [
    {
        "name": "Swagger Petstore v3 (OpenAPI 3.0)",
        "base_url": "https://petstore3.swagger.io/api/v3",
        "openapi_url": "https://petstore3.swagger.io/api/v3/openapi.json",
        "host": "petstore3.swagger.io",
        "mode": TestingMode.EXPLORATORY,
        "manual_endpoints": [],
    },
    {
        "name": "JSONPlaceholder (Reference REST Sandbox)",
        "base_url": "https://jsonplaceholder.typicode.com",
        "openapi_url": None,
        "host": "jsonplaceholder.typicode.com",
        "mode": TestingMode.SMOKE,
        "manual_endpoints": [
            {"method": "GET", "path": "/posts", "summary": "List posts"},
            {"method": "GET", "path": "/posts/1", "summary": "Get single post"},
            {"method": "GET", "path": "/users", "summary": "List users"},
            {"method": "GET", "path": "/users/1", "summary": "Get single user"},
            {"method": "GET", "path": "/todos/1", "summary": "Get single todo"},
            {"method": "GET", "path": "/comments", "summary": "List comments"},
        ],
    },
    {
        "name": "DummyJSON (E-Commerce Testing API)",
        "base_url": "https://dummyjson.com",
        "openapi_url": None,
        "host": "dummyjson.com",
        "mode": TestingMode.EXPLORATORY,
        "manual_endpoints": [
            {"method": "GET", "path": "/products", "summary": "List products"},
            {"method": "GET", "path": "/products/1", "summary": "Get product 1"},
            {"method": "GET", "path": "/products/categories", "summary": "List categories"},
            {"method": "GET", "path": "/users", "summary": "List users"},
            {"method": "GET", "path": "/carts", "summary": "List carts"},
            {"method": "GET", "path": "/posts/1", "summary": "Get post 1"},
        ],
    },
    {
        "name": "Restful-Booker (QA Testing Sandbox)",
        "base_url": "https://restful-booker.herokuapp.com",
        "openapi_url": None,
        "host": "restful-booker.herokuapp.com",
        "mode": TestingMode.SMOKE,
        "manual_endpoints": [
            {"method": "GET", "path": "/ping", "summary": "Health check ping"},
            {"method": "GET", "path": "/booking", "summary": "List booking IDs"},
            {"method": "GET", "path": "/booking/1", "summary": "Get booking 1"},
        ],
    },
    {
        "name": "PokeAPI v2 (Public Paginated REST API)",
        "base_url": "https://pokeapi.co/api/v2",
        "openapi_url": None,
        "host": "pokeapi.co",
        "mode": TestingMode.SMOKE,
        "manual_endpoints": [
            {"method": "GET", "path": "/pokemon?limit=5", "summary": "List paginated pokemon"},
            {"method": "GET", "path": "/pokemon/pikachu", "summary": "Get Pikachu resource"},
            {"method": "GET", "path": "/type/electric", "summary": "Get Electric type"},
            {"method": "GET", "path": "/ability/static", "summary": "Get Static ability"},
        ],
    },
]


async def main() -> None:
    store = RunStore("data/external_validation.db")
    rows = []
    try:
        for t in TARGETS:
            orch = AutonomousAPIOrchestrator(store=store)
            cfg = RunConfig(
                target_base_url=t["base_url"],
                openapi_url=t["openapi_url"],
                manual_endpoints=t["manual_endpoints"],
                mode=t["mode"],
                provider=ProviderKind.DETERMINISTIC,
                environment=f"external-{t['host']}",
                allowed_hosts=[t["host"]],
                read_only=True,
                allow_destructive=False,
                max_requests=25,
                rate_limit_rps=5.0,
                response_time_threshold_ms=2500.0,
                run_schemathesis=False,
            )
            summary, findings, execs = await orch.run(cfg)
            avg_lat = round(sum(e.latency_ms for e in execs) / len(execs), 1) if execs else 0.0
            rows.append({
                "name": t["name"],
                "base_url": t["base_url"],
                "mode": t["mode"].value,
                "status": summary.status.value,
                "endpoints_discovered": summary.endpoints_discovered,
                "endpoints_tested": summary.endpoints_tested,
                "total_requests": summary.total_requests,
                "pass_rate": summary.pass_rate,
                "confirmed_defects": summary.confirmed_defects,
                "avg_latency_ms": avg_lat,
                "duration_seconds": summary.duration_seconds,
                "cost_usd": summary.estimated_cost_usd,
                "findings": [
                    {
                        "defect_id": f.defect_id,
                        "severity": f.severity.value,
                        "title": f.title,
                        "endpoint": f"{f.method} {f.endpoint}",
                        "expected": f.expected_result,
                        "actual": f.actual_result,
                    }
                    for f in findings
                ],
            })
        print(json.dumps(rows, indent=2))
        Path("data/external_validation_results.json").write_text(json.dumps(rows, indent=2), encoding="utf-8")
    finally:
        store.close()


if __name__ == "__main__":
    asyncio.run(main())
