"""Control Plane REST & SSE API powering the AI API Quality & Performance Engineering Dashboard."""

from __future__ import annotations

import asyncio
import io
import json
import os
import uuid
import zipfile
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, PlainTextResponse, Response, StreamingResponse
from pydantic import BaseModel, Field

from api_qa_agent.agents.orchestrator import AutonomousAPIOrchestrator
from api_qa_agent.agents.regression_gen import RegressionGenerationAgent
from api_qa_agent.core.models import (
    PerformanceThreshold,
    RunConfig,
    RunStatus,
    RunSummary,
)
from api_qa_agent.core.policy import CancellationToken, SafetyPolicy
from api_qa_agent.core.storage import RunStore
from api_qa_agent.migration.comparator import MigrationParityComparator
from api_qa_agent.performance.k6_runner import PerformanceEngine
from api_qa_agent.reporting.exporter import ReportExporter


class RetestUpdateRequest(BaseModel):
    retest_status: str = Field(..., pattern="^(open|in_progress|fixed|verified|wont_fix)$")


class ChatPreviewRequest(BaseModel):
    message: str
    current_instructions: str = ""


class PerformanceTriggerRequest(BaseModel):
    run_id: str | None = None
    target_base_url: str = "http://127.0.0.1:8200"
    endpoint: str = "/api/v1/routes"
    profile: str = "load"
    method: str = "GET"
    vus: int = 6
    duration_seconds: int = 4
    allowed_hosts: list[str] = Field(default_factory=lambda: ["localhost", "127.0.0.1"])
    max_p95_ms: float = 150.0


class MigrationTriggerRequest(BaseModel):
    run_id: str | None = None
    legacy_base_url: str
    replacement_base_url: str
    allowed_hosts: list[str] = Field(default_factory=lambda: ["localhost", "127.0.0.1"])
    requests_to_compare: list[dict[str, Any]] = Field(
        default_factory=lambda: [{"method": "GET", "path": "/health"}]
    )
    excluded_fields: list[str] = Field(
        default_factory=lambda: ["clearance_id", "shipment_id", "tracking_number", "created_at", "updated_at", "timestamp", "request_id", "trace_id"]
    )


def create_server(db_path: str | None = None, regression_dir: str = "regression_suite") -> FastAPI:
    resolved_db = db_path or os.environ.get("SQLITE_DB_PATH", "data/api_quality_agent.db")
    store = RunStore(resolved_db)
    exporter = ReportExporter()
    reg_gen = RegressionGenerationAgent()

    active_tokens: dict[str, CancellationToken] = {}
    run_events: dict[str, list[dict[str, Any]]] = {}
    run_subscribers: dict[str, list[asyncio.Queue[dict[str, Any]]]] = {}

    app = FastAPI(
        title="AI API Quality & Performance Engineering Agent — Control Plane",
        version="1.0.0",
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:3050", "http://127.0.0.1:3050", "http://localhost:3000", "http://127.0.0.1:3000"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    async def _broadcast(event: dict[str, Any]) -> None:
        rid = event["run_id"]
        run_events.setdefault(rid, []).append(event)
        if len(run_events[rid]) > 300:
            run_events[rid] = run_events[rid][-300:]
        for q in list(run_subscribers.get(rid, [])):
            await q.put(event)

    @app.get("/api/health")
    async def api_health() -> dict[str, Any]:
        return {"status": "ok", "service": "api-qa-control-plane", "db_path": str(resolved_db)}

    @app.get("/api/overview")
    async def get_overview() -> dict[str, Any]:
        runs = store.list_runs(limit=50)
        defects = store.get_defects()
        perf = store.get_performance_runs()
        migs = store.get_migration_comparisons()
        evals = store.get_evaluations()

        latest = runs[0] if runs else None
        total_confirmed = sum(1 for d in defects if d.classification.value == "confirmed")
        total_suspected = sum(1 for d in defects if d.classification.value == "suspected")
        total_cost = round(sum(r.estimated_cost_usd for r in runs), 6)
        avg_pass_rate = round(sum(r.pass_rate for r in runs) / len(runs), 1) if runs else 0.0

        return {
            "latest_run": latest.model_dump(mode="json") if latest else None,
            "total_runs": len(runs),
            "total_endpoints_discovered": latest.endpoints_discovered if latest else 0,
            "endpoints_tested": latest.endpoints_tested if latest else 0,
            "coverage_pct": latest.coverage_pct if latest else 0.0,
            "confirmed_defects": latest.confirmed_defects if latest else 0,
            "suspected_defects": latest.suspected_defects if latest else 0,
            "total_confirmed_all_runs": total_confirmed,
            "total_suspected_all_runs": total_suspected,
            "pass_rate": latest.pass_rate if latest else avg_pass_rate,
            "execution_time_s": latest.duration_seconds if latest else 0.0,
            "ai_cost_usd": total_cost,
            "active_run_ids": [rid for rid, tok in active_tokens.items() if not tok.is_stopped],
            "recent_runs": [r.model_dump(mode="json") for r in runs[:10]],
            "performance_runs_count": len(perf),
            "migration_comparisons_count": len(migs),
            "evaluations_count": len(evals),
        }

    @app.get("/api/runs")
    async def list_runs(limit: int = 50) -> list[dict[str, Any]]:
        return [r.model_dump(mode="json") for r in store.list_runs(limit=limit)]

    @app.get("/api/runs/{run_id}")
    async def get_run(run_id: str) -> dict[str, Any]:
        run = store.get_run(run_id)
        if not run:
            raise HTTPException(status_code=404, detail="Run not found")
        return {
            "summary": run.model_dump(mode="json"),
            "endpoints": [e.model_dump(mode="json") for e in store.get_endpoints(run_id)],
            "executions": [x.model_dump(mode="json") for x in store.get_executions(run_id)],
            "defects": [d.model_dump(mode="json") for d in store.get_defects(run_id)],
            "events": run_events.get(run_id, []),
        }

    @app.post("/api/runs", status_code=202)
    async def start_run(config: RunConfig) -> dict[str, Any]:
        run_id = f"run_{uuid.uuid4().hex[:10]}"
        cancel_token = CancellationToken()
        active_tokens[run_id] = cancel_token
        run_events[run_id] = []

        # Persist initial pending summary immediately so UI can navigate to it
        init_summary = RunSummary(
            run_id=run_id,
            status=RunStatus.RUNNING,
            mode=config.mode,
            provider=config.provider,
            model_name=config.model_name or config.provider.value,
            target_base_url=config.target_base_url,
            environment=config.environment,
        )
        store.save_run(init_summary)

        async def _worker() -> None:
            try:
                orch = AutonomousAPIOrchestrator(store=store, on_event=_broadcast)
                await orch.run(config, cancel_token=cancel_token, run_id=run_id)
            finally:
                active_tokens.pop(run_id, None)

        asyncio.create_task(_worker())
        return {"run_id": run_id, "status": "running"}

    @app.post("/api/runs/{run_id}/stop")
    async def stop_run(run_id: str) -> dict[str, Any]:
        tok = active_tokens.get(run_id)
        if not tok:
            return {"run_id": run_id, "stopped": False, "message": "Run is not currently active"}
        tok.stop("Emergency stop triggered from Dashboard")
        store.log_audit(run_id, "emergency_stop", "triggered", {"source": "api"})
        await _broadcast({"run_id": run_id, "type": "emergency_stop", "message": "Emergency stop triggered"})
        return {"run_id": run_id, "stopped": True}

    @app.get("/api/runs/{run_id}/events")
    async def stream_run_events(run_id: str) -> StreamingResponse:
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        run_subscribers.setdefault(run_id, []).append(q)

        async def _gen():
            try:
                for past in list(run_events.get(run_id, [])):
                    yield f"data: {json.dumps(past)}\n\n"
                while True:
                    try:
                        ev = await asyncio.wait_for(q.get(), timeout=15.0)
                        yield f"data: {json.dumps(ev)}\n\n"
                        if ev.get("type") in ("run_finished", "emergency_stop"):
                            break
                    except asyncio.TimeoutError:
                        yield ": keep-alive\n\n"
                        if run_id not in active_tokens:
                            break
            finally:
                subs = run_subscribers.get(run_id, [])
                if q in subs:
                    subs.remove(q)

        return StreamingResponse(_gen(), media_type="text/event-stream")

    @app.get("/api/defects")
    async def list_defects(run_id: str | None = None, severity: str | None = None, classification: str | None = None) -> list[dict[str, Any]]:
        items = store.get_defects(run_id=run_id)
        if severity:
            items = [d for d in items if d.severity.value == severity.lower()]
        if classification:
            items = [d for d in items if d.classification.value == classification.lower()]
        return [d.model_dump(mode="json") for d in items]

    @app.patch("/api/defects/{defect_id}/retest")
    async def update_defect_retest(defect_id: str, payload: RetestUpdateRequest) -> dict[str, Any]:
        updated = store.update_defect_retest(defect_id, payload.retest_status)
        if not updated:
            raise HTTPException(status_code=404, detail="Defect not found")
        return updated.model_dump(mode="json")

    @app.get("/api/reports/{run_id}/{fmt}")
    async def download_report(run_id: str, fmt: str) -> Response:
        run = store.get_run(run_id)
        if not run:
            raise HTTPException(status_code=404, detail="Run not found")
        defects = store.get_defects(run_id)
        perf = store.get_performance_runs(run_id)
        mig = store.get_migration_comparisons(run_id)
        f = fmt.lower()

        if f == "json":
            return Response(
                content=exporter.export_json(run, defects, perf, mig),
                media_type="application/json",
                headers={"Content-Disposition": f'attachment; filename="report_{run_id}.json"'},
            )
        if f == "csv":
            return PlainTextResponse(
                content=exporter.export_csv(defects),
                media_type="text/csv",
                headers={"Content-Disposition": f'attachment; filename="defects_{run_id}.csv"'},
            )
        if f in ("md", "markdown"):
            return PlainTextResponse(
                content=exporter.export_markdown(run, defects, perf, mig),
                media_type="text/markdown",
                headers={"Content-Disposition": f'attachment; filename="report_{run_id}.md"'},
            )
        if f == "jira":
            return Response(
                content=exporter.export_jira(run, defects),
                media_type="application/json",
                headers={"Content-Disposition": f'attachment; filename="jira_{run_id}.json"'},
            )
        if f == "html":
            return HTMLResponse(
                content=exporter.export_html(run, defects, perf, mig),
                headers={"Content-Disposition": f'inline; filename="report_{run_id}.html"'},
            )
        if f == "pdf":
            pdf_bytes = exporter.export_pdf(run, defects, perf)
            return Response(
                content=pdf_bytes,
                media_type="application/pdf",
                headers={"Content-Disposition": f'attachment; filename="report_{run_id}.pdf"'},
            )
        raise HTTPException(status_code=400, detail=f"Unsupported export format '{fmt}'")

    @app.post("/api/regression/generate/{run_id}")
    async def generate_regression(run_id: str) -> dict[str, Any]:
        run = store.get_run(run_id)
        if not run:
            raise HTTPException(status_code=404, detail="Run not found")
        eps = store.get_endpoints(run_id)
        defects = store.get_defects(run_id)
        res = reg_gen.generate_suite(regression_dir, run.target_base_url, eps, defects, run_id)
        for d in defects:
            store.save_defect(d)
        run.regression_tests_generated = res["total_tests_generated"]
        store.save_run(run)
        return res

    @app.get("/api/regression/files")
    async def get_regression_files() -> dict[str, Any]:
        base = Path(regression_dir)
        files: list[dict[str, str]] = []
        if base.exists():
            for p in sorted(base.rglob("*")):
                if p.is_file() and "node_modules" not in p.parts and "playwright-report" not in p.parts and p.suffix in (".ts", ".json"):
                    rel = p.relative_to(base).as_posix()
                    files.append({"path": rel, "content": p.read_text(encoding="utf-8", errors="replace")})
        results_json = None
        res_file = base / "test-results" / "regression-results.json"
        if res_file.exists():
            try:
                results_json = json.loads(res_file.read_text(encoding="utf-8"))
            except Exception:
                results_json = None
        return {"output_dir": str(base), "files": files, "last_execution": results_json}

    @app.get("/api/regression/download")
    async def download_regression_zip() -> Response:
        base = Path(regression_dir)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            if base.exists():
                for p in sorted(base.rglob("*")):
                    if p.is_file() and "node_modules" not in p.parts and "playwright-report" not in p.parts:
                        zf.write(p, p.relative_to(base).as_posix())
        return Response(
            content=buf.getvalue(),
            media_type="application/zip",
            headers={"Content-Disposition": 'attachment; filename="playwright-regression-suite.zip"'},
        )

    @app.get("/api/performance")
    async def list_performance(run_id: str | None = None) -> list[dict[str, Any]]:
        return [p.model_dump(mode="json") for p in store.get_performance_runs(run_id=run_id)]

    @app.post("/api/performance/run")
    async def trigger_performance(req: PerformanceTriggerRequest) -> dict[str, Any]:
        policy = SafetyPolicy(allowed_hosts=req.allowed_hosts)
        engine = PerformanceEngine(policy=policy)
        rid = req.run_id or f"perf_standalone_{uuid.uuid4().hex[:6]}"
        res = await engine.run_profile(
            run_id=rid,
            target_base_url=req.target_base_url,
            endpoint=req.endpoint,
            profile=req.profile,
            method=req.method,
            vus=req.vus,
            duration_seconds=req.duration_seconds,
            thresholds=PerformanceThreshold(max_p95_ms=req.max_p95_ms),
        )
        store.save_performance_run(res)
        return res.model_dump(mode="json")

    @app.get("/api/migration")
    async def list_migration(run_id: str | None = None) -> list[dict[str, Any]]:
        return [m.model_dump(mode="json") for m in store.get_migration_comparisons(run_id=run_id)]

    @app.post("/api/migration/compare")
    async def trigger_migration(req: MigrationTriggerRequest) -> dict[str, Any]:
        policy = SafetyPolicy(allowed_hosts=req.allowed_hosts)
        comp = MigrationParityComparator(policy=policy)
        rid = req.run_id or f"mig_standalone_{uuid.uuid4().hex[:6]}"
        res = await comp.compare(
            run_id=rid,
            legacy_base_url=req.legacy_base_url,
            replacement_base_url=req.replacement_base_url,
            requests_to_compare=req.requests_to_compare,
            excluded_fields=req.excluded_fields,
        )
        store.save_migration_comparison(res)
        return res.model_dump(mode="json")

    @app.get("/api/benchmarks")
    async def list_benchmarks() -> list[dict[str, Any]]:
        return [e.model_dump(mode="json") for e in store.get_evaluations()]

    @app.get("/api/audit")
    async def list_audit(run_id: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        return store.get_audit_logs(run_id=run_id, limit=limit)

    @app.post("/api/chat/preview")
    async def preview_chat_customizations(payload: ChatPreviewRequest) -> dict[str, Any]:
        from api_qa_agent.agents.customizations import parse_user_instructions

        combined = "\n".join(p for p in [payload.current_instructions.strip(), payload.message.strip()] if p)
        parsed = parse_user_instructions(combined)
        reply = (
            "Got it — I updated your exploratory test plan with these active customizations:\n"
            + "\n".join(f"• {n}" for n in parsed.summary_notes)
        )
        return {
            "reply": reply,
            "combined_instructions": combined,
            "focus_paths": parsed.focus_paths,
            "exclude_paths": parsed.exclude_paths,
            "latency_threshold_ms": parsed.latency_threshold_ms,
            "custom_assertions": parsed.custom_assertions,
            "enforce_read_only": parsed.enforce_read_only,
            "summary_notes": parsed.summary_notes,
        }

    @app.get("/api/system/stack")
    async def get_system_stack() -> dict[str, Any]:
        import importlib.metadata
        import platform
        import subprocess
        from api_qa_agent.migration.comparator import find_oasdiff_binary
        from api_qa_agent.performance.k6_runner import find_k6_binary

        def _pkg_ver(name: str) -> str:
            try:
                return importlib.metadata.version(name)
            except Exception:
                return "installed"

        k6_bin = find_k6_binary()
        k6_ver = "Fallback (Python Async)"
        if k6_bin:
            try:
                out = subprocess.run([k6_bin, "version"], capture_output=True, text=True, timeout=5).stdout.strip()
                k6_ver = out.splitlines()[0] if out else "installed"
            except Exception:
                k6_ver = "installed"

        oas_bin = find_oasdiff_binary()
        oas_ver = "Fallback (Python Diff)"
        if oas_bin:
            try:
                out = subprocess.run([oas_bin, "--version"], capture_output=True, text=True, timeout=5).stdout.strip()
                oas_ver = out.splitlines()[0] if out else "installed"
            except Exception:
                oas_ver = "installed"

        gemini_ready = bool(os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY"))
        claude_ready = bool(os.environ.get("ANTHROPIC_API_KEY"))
        openai_ready = bool(os.environ.get("OPENAI_API_KEY"))

        return {
            "runtime": f"Python {platform.python_version()} ({platform.system()})",
            "components": [
                {
                    "name": "Google ADK (adk-python)",
                    "category": "AI Orchestration",
                    "version": _pkg_ver("google-adk"),
                    "license": "Apache 2.0",
                    "status": "Active (Key Configured)" if gemini_ready else "Ready (Deterministic Active)",
                    "purpose": "Multi-agent orchestration framework and native Google Gemini integration behind the pluggable AI provider layer.",
                },
                {
                    "name": "Multi-Provider AI Layer",
                    "category": "AI Orchestration",
                    "version": f"Gemini / Claude ({_pkg_ver('anthropic')}) / OpenAI ({_pkg_ver('openai')}) / Ollama",
                    "license": "MIT / Apache 2.0",
                    "status": "Active" if (gemini_ready or claude_ready or openai_ready) else "Deterministic Baseline ($0)",
                    "purpose": "Allows seamless switching across Gemini, Claude, OpenAI, local Ollama, and zero-cost Deterministic baseline with pre-flight budget caps.",
                },
                {
                    "name": "Schemathesis",
                    "category": "Contract & Schema Testing",
                    "version": _pkg_ver("schemathesis"),
                    "license": "MIT",
                    "status": "Active",
                    "purpose": "Automated OpenAPI 3.x contract validation, property-based fuzzing, and negative schema testing powered by Hypothesis.",
                },
                {
                    "name": "Grafana k6",
                    "category": "Performance Engineering",
                    "version": k6_ver,
                    "license": "AGPL-3.0 (External CLI)",
                    "status": "Active" if k6_bin else "Fallback Mode",
                    "purpose": "Executes baseline, load, stress, spike, and endurance performance tests measuring P50/P95/P99 latency, throughput (RPS), error rate, and regressions.",
                },
                {
                    "name": "oasdiff",
                    "category": "API Migration & Parity",
                    "version": oas_ver,
                    "license": "Apache 2.0",
                    "status": "Active" if oas_bin else "Fallback Mode",
                    "purpose": "Detects OpenAPI breaking changes and specification diffs between legacy and replacement API environments alongside runtime payload parity checks.",
                },
                {
                    "name": "Microsoft Playwright",
                    "category": "Zero-AI Regression Suite",
                    "version": "@playwright/test 1.50+",
                    "license": "Apache 2.0",
                    "status": "Active",
                    "purpose": "Runs generated TypeScript API regression tests deterministically in CI/CD via APIRequestContext at $0 AI operating cost.",
                },
                {
                    "name": "OpenTelemetry SDK",
                    "category": "Observability & Tracing",
                    "version": _pkg_ver("opentelemetry-sdk"),
                    "license": "Apache 2.0",
                    "status": "Active",
                    "purpose": "Propagates W3C traceparent headers and correlates server-side distributed spans to catch silent downstream failures behind HTTP 200 responses.",
                },
                {
                    "name": "FastAPI & Pydantic v2",
                    "category": "Backend & Benchmark API",
                    "version": f"FastAPI {_pkg_ver('fastapi')} / Pydantic {_pkg_ver('pydantic')}",
                    "license": "MIT",
                    "status": "Active",
                    "purpose": "Powers both the Control Plane REST/SSE server and the isolated Logistics & Package Delivery benchmark API.",
                },
                {
                    "name": "Next.js, React, Tailwind & Recharts",
                    "category": "Enterprise Dashboard",
                    "version": "Next.js 15 / React 19 / Tailwind v4",
                    "license": "MIT",
                    "status": "Active",
                    "purpose": "Renders live executive summaries, SSE execution timelines, defect triage, k6 performance charts, and benchmark comparisons.",
                },
                {
                    "name": "SQLite & ReportLab",
                    "category": "Storage & Reporting",
                    "version": f"SQLite 3 / ReportLab {_pkg_ver('reportlab')}",
                    "license": "Public Domain / BSD",
                    "status": "Active",
                    "purpose": "Stores execution history, defect records, performance runs, and audit logs locally; exports sanitized HTML, PDF, JSON, CSV, Markdown, and Jira reports.",
                },
            ],
        }

    return app


app = create_server()
