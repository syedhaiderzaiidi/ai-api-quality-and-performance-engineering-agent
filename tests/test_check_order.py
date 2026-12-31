"""Every kind of check gets a turn before repeats use up the budget, and skipped ones are reported."""

import json
import sqlite3

import httpx
import pytest

from api_qa_agent.agents.orchestrator import AutonomousAPIOrchestrator
from api_qa_agent.agents.planner import TestPlanningAgent
from api_qa_agent.core.models import (
    EndpointSpec,
    ParameterSpec,
    ProviderKind,
    RunConfig,
    RunSummary,
    SkippedCheck,
    TestingMode,
)
from api_qa_agent.core.storage import RunStore
from api_qa_agent.reporting.exporter import ReportExporter


def _plan(mode=TestingMode.EXPLORATORY):
    text = {"type": "string"}
    endpoints = [
        EndpointSpec(id="login", method="POST", path="/login"),
        EndpointSpec(id="me", method="GET", path="/me", auth_required=True),
        EndpointSpec(id="books", method="GET", path="/books"),
        EndpointSpec(id="book", method="GET", path="/books/{title}", auth_required=True,
                     parameters=[ParameterSpec(name="title", location="path", schema_def=text)]),
    ] + [
        EndpointSpec(id=f"s{i}", method="GET", path=f"/things{i}/{{name}}",
                     parameters=[ParameterSpec(name="name", location="path", schema_def=text)])
        for i in range(40)
    ]
    return TestPlanningAgent().build_plan(endpoints=endpoints, mode=mode, available_roles=["user_a", "user_b"])


def test_every_kind_of_check_runs_before_any_repeat():
    families = [s.family for s in _plan()]
    first_repeat = next(i for i, f in enumerate(families) if f == "quote_injection" and f in families[:i])

    for family in ("credential_enumeration", "weak_jwt_secret", "object_ownership", "invalid_identifier"):
        assert families.index(family) < first_repeat


def test_ordering_loses_nothing_and_keeps_list_requests_first():
    plan = _plan()
    positions = {s.id: i for i, s in enumerate(plan)}

    assert len(positions) == len(plan)
    assert sum(s.family == "quote_injection" for s in plan) == 41
    assert positions["pos_get_books"] < positions["owasp_owner_books_title"]


def test_authorization_mode_uses_the_same_order():
    families = [s.family for s in _plan(TestingMode.AUTH_AUTHZ)]
    last_positive = max(i for i, f in enumerate(families) if f == "positive")

    assert families.index("credential_enumeration") < last_positive


async def _run(max_requests):
    spec = {
        "openapi": "3.0.0",
        "info": {"title": "t", "version": "1"},
        "paths": {
            f"/a{i}/{{name}}": {"get": {
                "parameters": [{"name": "name", "in": "path", "required": True, "schema": {"type": "string"}}],
                "responses": {"200": {"description": "ok"}},
            }}
            for i in range(5)
        },
    }

    def handler(request):
        return httpx.Response(200, json=spec if request.url.path == "/openapi.json" else {})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://127.0.0.1:8200")
    store = RunStore(":memory:")
    try:
        cfg = RunConfig(
            target_base_url="http://127.0.0.1:8200", openapi_url="http://127.0.0.1:8200/openapi.json",
            provider=ProviderKind.DETERMINISTIC, max_requests=max_requests, rate_limit_rps=500.0,
        )
        summary, _, _ = await AutonomousAPIOrchestrator(store=store, http_client=client).run(cfg)
        return summary, store.get_run(summary.run_id)
    finally:
        await client.aclose()
        store.close()


@pytest.mark.asyncio
async def test_checks_cut_off_by_the_budget_are_reported_and_stored():
    summary, stored = await _run(max_requests=4)
    skipped = {s.check: s for s in summary.skipped_checks}

    assert skipped["quote_injection"].planned == 5
    assert 0 < skipped["quote_injection"].skipped < 5
    assert "not reached" in skipped["quote_injection"].reason
    assert stored.skipped_checks == summary.skipped_checks


@pytest.mark.asyncio
async def test_a_complete_run_reports_nothing_skipped():
    summary, _ = await _run(max_requests=150)

    assert summary.skipped_checks == []


def test_reports_list_checks_without_a_result():
    summary = RunSummary(
        run_id="r", status="completed", mode="exploratory", provider="deterministic", target_base_url="http://x",
        skipped_checks=[SkippedCheck(check="credential_enumeration", reason="not reached", skipped=1, planned=1)],
    )
    exporter = ReportExporter()

    for report in (exporter.export_markdown(summary, []), exporter.export_html(summary, [])):
        assert "credential_enumeration: 1 of 1 gave no result (not reached)" in report
    assert exporter.export_pdf(summary, []).startswith(b"%PDF")


def test_databases_from_before_this_column_still_open(tmp_path):
    path = tmp_path / "old.db"
    RunStore(path).close()
    conn = sqlite3.connect(path)
    conn.execute("ALTER TABLE runs DROP COLUMN skipped_checks_json")
    conn.execute(
        "INSERT INTO runs (run_id, status, mode, provider, target_base_url, started_at)"
        " VALUES ('old', 'completed', 'exploratory', 'deterministic', 'http://x', '2026-01-01')"
    )
    conn.commit()
    conn.close()

    store = RunStore(path)
    try:
        assert store.get_run("old").skipped_checks == []
    finally:
        store.close()


@pytest.mark.asyncio
async def test_username_enumeration_uses_the_login_name_when_the_token_has_none():
    ok = {"200": {"description": "ok"}}
    spec = {"openapi": "3.0.0", "info": {"title": "t", "version": "1"},
            "paths": {"/login": {"post": {"responses": ok}}, "/items": {"get": {"responses": ok}}}}
    tried = []

    def handler(request):
        if request.url.path == "/openapi.json":
            return httpx.Response(200, json=spec)
        if request.url.path != "/login":
            return httpx.Response(200, json={})
        body = json.loads(request.content)
        tried.append(body["username"])
        if body["password"] == "right":
            return httpx.Response(200, json={"token": "opaque"})
        return httpx.Response(400, json={"message": "wrong password" if body["username"] == "alice" else "no such user"})

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://127.0.0.1:8200")
    store = RunStore(":memory:")
    try:
        cfg = RunConfig(
            target_base_url="http://127.0.0.1:8200", openapi_url="http://127.0.0.1:8200/openapi.json",
            provider=ProviderKind.DETERMINISTIC, rate_limit_rps=500.0,
            credentials={"user_a": {"username": "alice", "password": "right"}},
        )
        summary, findings, _ = await AutonomousAPIOrchestrator(store=store, http_client=client).run(cfg)
    finally:
        await client.aclose()
        store.close()

    assert tried.count("alice") > 1
    assert any("credential_enumeration" in f.title for f in findings)
    assert summary.skipped_checks == []
