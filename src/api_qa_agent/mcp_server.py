"""Model Context Protocol (MCP) Server for the AI API Quality & Performance Engineering Agent.

Allows Gemini CLI, Antigravity, Claude Code, Cursor, or any MCP-compatible AI host to
invoke autonomous API exploration, Grafana k6 performance tests, oasdiff migration parity,
Playwright regression generation, report exports, and fresh run-scoped dashboards.
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

try:
    from mcp.server.mcpserver import MCPServer as _MCPServer
except ImportError:  # mcp 1.x fallback
    from mcp.server.fastmcp import FastMCP as _MCPServer  # type: ignore[no-redef]

from mcp.types import ToolAnnotations

from api_qa_agent.agents.orchestrator import AutonomousAPIOrchestrator
from api_qa_agent.agents.regression_gen import RegressionGenerationAgent
from api_qa_agent.core.models import (
    PerformanceThreshold,
    ProviderKind,
    RunConfig,
    TestingMode,
)
from api_qa_agent.core.policy import SafetyPolicy
from api_qa_agent.core.storage import RunStore
from api_qa_agent.migration.comparator import MigrationParityComparator
from api_qa_agent.performance.k6_runner import PerformanceEngine
from api_qa_agent.reporting.exporter import ReportExporter

mcp = _MCPServer("ai-api-quality-agent")

DEFAULT_DB = os.environ.get("SQLITE_DB_PATH", "data/api_quality_agent.db")
DASHBOARD_PORT = int(os.environ.get("DASHBOARD_PORT", "3050"))
API_PORT = int(os.environ.get("API_SERVER_PORT", "8100"))


def _port_open(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.3):
            return True
    except OSError:
        return False


def _ensure_dashboard_services() -> dict[str, Any]:
    """Idempotently ensure Control Plane (8100) and Next.js Dashboard (3050) are running."""
    repo_root = Path(__file__).resolve().parent.parent.parent
    started: list[str] = []

    if not _port_open(API_PORT):
        subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "api_qa_agent.server.app:app", "--host", "127.0.0.1", "--port", str(API_PORT), "--log-level", "warning"],
            cwd=str(repo_root),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        started.append(f"control-plane:{API_PORT}")

    if not _port_open(DASHBOARD_PORT):
        dash_dir = repo_root / "dashboard"
        npm_cmd = "npm.cmd" if os.name == "nt" else "npm"
        if (dash_dir / ".next").exists():
            subprocess.Popen(
                [npm_cmd, "run", "start"],
                cwd=str(dash_dir),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            started.append(f"dashboard:{DASHBOARD_PORT}")

    if started:
        for _ in range(25):
            if _port_open(API_PORT) and _port_open(DASHBOARD_PORT):
                break
            time.sleep(0.2)

    return {
        "control_plane_ready": _port_open(API_PORT),
        "dashboard_ready": _port_open(DASHBOARD_PORT),
        "started": started,
    }


# Sends live requests, including writes unless read_only is set.
@mcp.tool(
    annotations=ToolAnnotations(
        readOnlyHint=False, destructiveHint=True, idempotentHint=False, openWorldHint=True
    )
)
async def explore_api(
    target_base_url: str,
    mode: str = "exploratory",
    provider: str = "deterministic",
    custom_instructions: str = "",
    openapi_url: str | None = None,
    read_only: bool = False,
    allow_destructive: bool = False,
    max_requests: int = 150,
    allowed_hosts: list[str] | None = None,
    credentials: dict[str, dict[str, str]] | None = None,
    launch_dashboard: bool = True,
    isolated_dashboard: bool = False,
) -> dict[str, Any]:
    """Run an autonomous API exploration test and return findings plus a fresh run-scoped dashboard URL.

    Every invocation creates a brand-new unique run_id and dashboard URL (http://localhost:3050/?run_id=<run_id>)
    so each test run opens in its own clean, isolated dashboard view.
    Set isolated_dashboard=True to append &isolated=1 (hides prior run history in the UI).
    """
    host = (urlparse(target_base_url).hostname or "").lower()
    hosts = list(dict.fromkeys([*(allowed_hosts or ["localhost", "127.0.0.1"]), *([host] if host else [])]))

    cfg = RunConfig(
        target_base_url=target_base_url,
        openapi_url=openapi_url,
        mode=TestingMode(mode.lower()),
        provider=ProviderKind(provider.lower()),
        environment="mcp-session",
        allowed_hosts=hosts,
        read_only=read_only,
        allow_destructive=allow_destructive,
        max_requests=max_requests,
        credentials=credentials or {},
        custom_instructions=custom_instructions,
        run_schemathesis=False,
    )

    store = RunStore(DEFAULT_DB)
    try:
        orch = AutonomousAPIOrchestrator(store=store)
        summary, findings, _ = await orch.run(cfg)
    finally:
        store.close()

    svc_status = _ensure_dashboard_services() if launch_dashboard else {}
    iso_q = "&isolated=1" if isolated_dashboard else ""
    dashboard_url = f"http://localhost:{DASHBOARD_PORT}/?run_id={summary.run_id}{iso_q}"

    return {
        "run_id": summary.run_id,
        "status": summary.status.value,
        "dashboard_url": dashboard_url,
        "services": svc_status,
        "summary": {
            "target": summary.target_base_url,
            "mode": summary.mode.value,
            "provider": summary.provider.value,
            "endpoints_discovered": summary.endpoints_discovered,
            "endpoints_tested": summary.endpoints_tested,
            "coverage_pct": summary.coverage_pct,
            "pass_rate": summary.pass_rate,
            "confirmed_defects": summary.confirmed_defects,
            "suspected_defects": summary.suspected_defects,
            "duration_seconds": summary.duration_seconds,
            "estimated_cost_usd": summary.estimated_cost_usd,
        },
        "skipped_checks": [s.describe() for s in summary.skipped_checks],
        "top_defects": [
            {
                "defect_id": f.defect_id,
                "severity": f.severity.value,
                "title": f.title,
                "endpoint": f"{f.method} {f.endpoint}",
                "expected": f.expected_result,
                "actual": f.actual_result,
                "business_impact": f.business_impact,
            }
            for f in findings[:10]
        ],
    }


# Generates load, and the caller can choose a mutating HTTP method.
@mcp.tool(
    annotations=ToolAnnotations(
        readOnlyHint=False, destructiveHint=True, idempotentHint=False, openWorldHint=True
    )
)
async def run_performance_test(
    target_base_url: str,
    endpoint: str = "/api/v1/routes",
    profile: str = "load",
    method: str = "GET",
    vus: int = 6,
    duration_seconds: int = 4,
    max_p95_ms: float = 150.0,
    run_id: str | None = None,
    allowed_hosts: list[str] | None = None,
) -> dict[str, Any]:
    """Run a Grafana k6 performance test (baseline, load, stress, spike, endurance) against an authorized endpoint."""
    host = (urlparse(target_base_url).hostname or "").lower()
    hosts = list(dict.fromkeys([*(allowed_hosts or ["localhost", "127.0.0.1"]), *([host] if host else [])]))
    policy = SafetyPolicy(allowed_hosts=hosts)
    engine = PerformanceEngine(policy=policy)

    rid = run_id or f"run_perf_{int(time.time())}"
    res = await engine.run_profile(
        run_id=rid,
        target_base_url=target_base_url,
        endpoint=endpoint,
        profile=profile,
        method=method,
        vus=vus,
        duration_seconds=duration_seconds,
        thresholds=PerformanceThreshold(max_p95_ms=max_p95_ms),
    )

    store = RunStore(DEFAULT_DB)
    try:
        store.save_performance_run(res)
    finally:
        store.close()

    return {
        **res.model_dump(mode="json"),
        "dashboard_url": f"http://localhost:{DASHBOARD_PORT}/?run_id={rid}",
    }


# Replays caller-supplied requests, which may mutate either API.
@mcp.tool(
    annotations=ToolAnnotations(
        readOnlyHint=False, destructiveHint=True, idempotentHint=False, openWorldHint=True
    )
)
async def compare_api_migration(
    legacy_base_url: str,
    replacement_base_url: str,
    requests_to_compare: list[dict[str, Any]] | None = None,
    excluded_fields: list[str] | None = None,
    run_id: str | None = None,
    allowed_hosts: list[str] | None = None,
) -> dict[str, Any]:
    """Compare legacy and replacement APIs using oasdiff breaking-change detection and runtime payload parity."""
    h1 = (urlparse(legacy_base_url).hostname or "").lower()
    h2 = (urlparse(replacement_base_url).hostname or "").lower()
    hosts = list(dict.fromkeys([*(allowed_hosts or ["localhost", "127.0.0.1"]), *([h1] if h1 else []), *([h2] if h2 else [])]))

    policy = SafetyPolicy(allowed_hosts=hosts)
    comp = MigrationParityComparator(policy=policy)
    rid = run_id or f"run_mig_{int(time.time())}"
    res = await comp.compare(
        run_id=rid,
        legacy_base_url=legacy_base_url,
        replacement_base_url=replacement_base_url,
        requests_to_compare=requests_to_compare or [{"method": "GET", "path": "/health"}],
        excluded_fields=excluded_fields,
    )

    store = RunStore(DEFAULT_DB)
    try:
        store.save_migration_comparison(res)
    finally:
        store.close()

    return {
        **res.model_dump(mode="json"),
        "dashboard_url": f"http://localhost:{DASHBOARD_PORT}/?run_id={rid}",
    }


# Overwrites generated files in output_dir.
@mcp.tool(
    annotations=ToolAnnotations(
        readOnlyHint=False, destructiveHint=True, idempotentHint=True, openWorldHint=False
    )
)
def generate_playwright_regression(run_id: str, output_dir: str = "regression_suite") -> dict[str, Any]:
    """Convert confirmed defects and verified workflows from a run into standalone zero-AI Playwright TypeScript tests."""
    store = RunStore(DEFAULT_DB)
    try:
        run = store.get_run(run_id)
        if not run:
            return {"error": f"Run '{run_id}' not found"}
        gen = RegressionGenerationAgent()
        res = gen.generate_suite(output_dir, run.target_base_url, store.get_endpoints(run_id), store.get_defects(run_id), run_id)
        run.regression_tests_generated = res["total_tests_generated"]
        store.save_run(run)
        return res
    finally:
        store.close()


# Overwrites the file at output_path.
@mcp.tool(
    annotations=ToolAnnotations(
        readOnlyHint=False, destructiveHint=True, idempotentHint=True, openWorldHint=False
    )
)
def export_defect_report(run_id: str, fmt: str = "markdown", output_path: str | None = None) -> dict[str, Any]:
    """Export a sanitized defect & quality report (html, pdf, json, csv, markdown, jira) for a run."""
    store = RunStore(DEFAULT_DB)
    try:
        run = store.get_run(run_id)
        if not run:
            return {"error": f"Run '{run_id}' not found"}
        defects = store.get_defects(run_id)
        perf = store.get_performance_runs(run_id)
        mig = store.get_migration_comparisons(run_id)
        exp = ReportExporter()
        f = fmt.lower()
        target = Path(output_path or f"data/report_{run_id}.{f if f != 'markdown' else 'md'}")
        target.parent.mkdir(parents=True, exist_ok=True)
        if f == "pdf":
            target.write_bytes(exp.export_pdf(run, defects, perf))
        elif f == "html":
            target.write_text(exp.export_html(run, defects, perf, mig), encoding="utf-8")
        elif f == "json":
            target.write_text(exp.export_json(run, defects, perf, mig), encoding="utf-8")
        elif f == "csv":
            target.write_text(exp.export_csv(defects), encoding="utf-8")
        elif f == "jira":
            target.write_text(exp.export_jira(run, defects), encoding="utf-8")
        else:
            target.write_text(exp.export_markdown(run, defects, perf, mig), encoding="utf-8")
        return {"run_id": run_id, "format": f, "output_path": str(target.resolve()), "defects_count": len(defects)}
    finally:
        store.close()


# May start local dashboard processes; changes no data.
@mcp.tool(
    annotations=ToolAnnotations(
        readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False
    )
)
def get_dashboard_url(
    run_id: str | None = None,
    ensure_running: bool = True,
    isolated: bool = False,
) -> dict[str, Any]:
    """Ensure the Control Plane and Enterprise Dashboard are running and return a fresh run-scoped dashboard URL."""
    status = _ensure_dashboard_services() if ensure_running else {}
    if run_id:
        iso_q = "&isolated=1" if isolated else ""
        url = f"http://localhost:{DASHBOARD_PORT}/?run_id={run_id}{iso_q}"
    else:
        url = f"http://localhost:{DASHBOARD_PORT}/"
    return {"dashboard_url": url, "run_id": run_id, "isolated": isolated, **status}


def main() -> None:
    """Launch MCP server over stdio (default) or streamable-http (for ChatGPT / remote MCP connectors)."""
    import argparse

    parser = argparse.ArgumentParser(description="AI API Quality & Performance Engineering Agent MCP Server")
    parser.add_argument(
        "--transport",
        choices=["stdio", "streamable-http", "sse"],
        default=os.environ.get("MCP_TRANSPORT", "stdio"),
        help="MCP transport protocol (stdio for Antigravity/Gemini/Claude/Cursor/Copilot; streamable-http for ChatGPT/remote)",
    )
    parser.add_argument("--host", default="127.0.0.1", help="Bind host for HTTP/SSE transport")
    parser.add_argument("--port", type=int, default=8150, help="Bind port for HTTP/SSE transport")
    args = parser.parse_args()

    if args.transport == "stdio":
        mcp.run(transport="stdio")
    else:
        mcp.settings.host = args.host
        mcp.settings.port = args.port
        mcp.run(transport=args.transport)


if __name__ == "__main__":
    main()
