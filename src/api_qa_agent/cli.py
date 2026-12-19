"""Command-Line Interface for the AI API Quality & Performance Engineering Agent."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import typer
import uvicorn

from api_qa_agent.agents.orchestrator import AutonomousAPIOrchestrator
from api_qa_agent.agents.regression_gen import RegressionGenerationAgent
from api_qa_agent.core.models import PerformanceThreshold, ProviderKind, RunConfig, TestingMode
from api_qa_agent.core.policy import SafetyPolicy
from api_qa_agent.core.storage import RunStore
from api_qa_agent.performance.k6_runner import PerformanceEngine
from api_qa_agent.reporting.exporter import ReportExporter

app = typer.Typer(help="AI API Quality & Performance Engineering Agent CLI")


@app.command()
def explore(
    target: str = typer.Option("http://127.0.0.1:8200", help="Authorized target API base URL"),
    mode: TestingMode = typer.Option(TestingMode.EXPLORATORY, help="Testing mode"),
    provider: ProviderKind = typer.Option(ProviderKind.DETERMINISTIC, help="AI provider"),
    read_only: bool = typer.Option(False, help="Block all mutating HTTP requests"),
    max_requests: int = typer.Option(150, help="Maximum HTTP request budget"),
    db_path: str = typer.Option("data/api_quality_agent.db", help="SQLite DB path"),
) -> None:
    """Run an autonomous API exploration session."""
    store = RunStore(db_path)
    cfg = RunConfig(
        target_base_url=target,
        mode=mode,
        provider=provider,
        read_only=read_only,
        max_requests=max_requests,
    )
    orch = AutonomousAPIOrchestrator(store=store)
    summary, findings, _ = asyncio.run(orch.run(cfg))
    typer.echo(json.dumps(summary.model_dump(mode="json"), indent=2))
    typer.echo(f"Defects recorded: {len(findings)}")
    store.close()


@app.command()
def perf(
    target: str = typer.Option("http://127.0.0.1:8200", help="Authorized target base URL"),
    endpoint: str = typer.Option("/api/v1/routes", help="Endpoint path"),
    profile: str = typer.Option("load", help="baseline | load | stress | spike | endurance"),
    vus: int = typer.Option(6, help="Virtual users"),
    duration: int = typer.Option(4, help="Duration seconds"),
) -> None:
    """Run a Grafana k6 performance profile."""
    policy = SafetyPolicy(allowed_hosts=["localhost", "127.0.0.1"])
    engine = PerformanceEngine(policy)
    res = asyncio.run(
        engine.run_profile(
            run_id="cli_perf",
            target_base_url=target,
            endpoint=endpoint,
            profile=profile,
            vus=vus,
            duration_seconds=duration,
            thresholds=PerformanceThreshold(),
        )
    )
    typer.echo(json.dumps(res.model_dump(mode="json"), indent=2))


@app.command()
def generate_regression(
    run_id: str = typer.Argument(..., help="Completed run ID in SQLite store"),
    output_dir: str = typer.Option("regression_suite", help="Output Playwright project folder"),
    db_path: str = typer.Option("data/api_quality_agent.db", help="SQLite DB path"),
) -> None:
    """Generate a zero-AI Playwright TypeScript regression suite from a completed run."""
    store = RunStore(db_path)
    run = store.get_run(run_id)
    if not run:
        raise typer.BadParameter(f"Run {run_id} not found")
    gen = RegressionGenerationAgent()
    res = gen.generate_suite(output_dir, run.target_base_url, store.get_endpoints(run_id), store.get_defects(run_id), run_id)
    typer.echo(json.dumps(res, indent=2))
    store.close()


@app.command()
def export_report(
    run_id: str = typer.Argument(..., help="Completed run ID"),
    fmt: str = typer.Option("markdown", help="html | pdf | json | csv | markdown | jira"),
    output: str = typer.Option("report_out.md", help="Output file path"),
    db_path: str = typer.Option("data/api_quality_agent.db", help="SQLite DB path"),
) -> None:
    """Export a sanitized defect & quality report."""
    store = RunStore(db_path)
    run = store.get_run(run_id)
    if not run:
        raise typer.BadParameter(f"Run {run_id} not found")
    exp = ReportExporter()
    defects = store.get_defects(run_id)
    perf_runs = store.get_performance_runs(run_id)
    migs = store.get_migration_comparisons(run_id)
    out = Path(output)
    if fmt == "pdf":
        out.write_bytes(exp.export_pdf(run, defects, perf_runs))
    elif fmt == "html":
        out.write_text(exp.export_html(run, defects, perf_runs, migs), encoding="utf-8")
    elif fmt == "json":
        out.write_text(exp.export_json(run, defects, perf_runs, migs), encoding="utf-8")
    elif fmt == "csv":
        out.write_text(exp.export_csv(defects), encoding="utf-8")
    elif fmt == "jira":
        out.write_text(exp.export_jira(run, defects), encoding="utf-8")
    else:
        out.write_text(exp.export_markdown(run, defects, perf_runs, migs), encoding="utf-8")
    typer.echo(f"Exported {fmt} report to {out}")
    store.close()


@app.command()
def serve(port: int = typer.Option(8100, help="Control plane port")) -> None:
    """Start the Control Plane API & SSE server."""
    uvicorn.run("api_qa_agent.server.app:app", host="127.0.0.1", port=port)


if __name__ == "__main__":
    app()
