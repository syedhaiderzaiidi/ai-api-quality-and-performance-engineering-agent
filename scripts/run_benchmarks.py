"""Real live benchmark runner: executes repeated seeded/clean runs, k6 perf tests, oasdiff migration parity, and public API check."""

from __future__ import annotations

import asyncio
import json
import socket
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import httpx
import uvicorn

from api_qa_agent.agents.orchestrator import AutonomousAPIOrchestrator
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
from benchmark_api.app import create_app
from evaluator.scorer import BenchmarkEvaluator


def _start_uvicorn_thread(mode: str, port: int) -> tuple[uvicorn.Server, threading.Thread]:
    app = create_app(mode)
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error")
    server = uvicorn.Server(config)
    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    # Wait until port accepts TCP connections
    for _ in range(50):
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                break
        except OSError:
            time.sleep(0.1)
    return server, t


def _stop_server(server: uvicorn.Server, t: threading.Thread) -> None:
    server.should_exit = True
    t.join(timeout=3.0)


async def run_all_benchmarks(db_path: str = "data/api_quality_agent.db") -> dict:
    store = RunStore(db_path)
    evaluator = BenchmarkEvaluator()

    # Start isolated live HTTP benchmark servers
    srv_seeded, t_seeded = _start_uvicorn_thread("seeded", 8210)
    srv_clean, t_clean = _start_uvicorn_thread("clean", 8211)
    srv_v1, t_v1 = _start_uvicorn_thread("legacy_v1", 8212)
    srv_v2, t_v2 = _start_uvicorn_thread("v2_migration", 8213)

    results_summary: dict = {}
    try:
        # 1. Repeated Deterministic Baseline Runs (3x) on Seeded Logistics API (live HTTP + Schemathesis!)
        seeded_cards = []
        primary_seeded_run_id = ""
        for idx in range(3):
            orch = AutonomousAPIOrchestrator(store=store)
            cfg = RunConfig(
                target_base_url="http://127.0.0.1:8210",
                mode=TestingMode.EXPLORATORY,
                provider=ProviderKind.DETERMINISTIC,
                environment="benchmark-seeded",
                allowed_hosts=["127.0.0.1", "localhost"],
                max_requests=220,
                rate_limit_rps=100.0,
                credentials={
                    "dispatcher": {"email": "dispatcher@swiftroute.test", "password": "dispatch123"},
                    "customer_a": {"email": "customer_a@acme.test", "password": "acme123"},
                },
                run_schemathesis=(idx == 0),
            )
            summary, findings, execs = await orch.run(cfg)
            if idx == 0:
                primary_seeded_run_id = summary.run_id
            eps = store.get_endpoints(summary.run_id)
            card = evaluator.score_run(summary, findings, eps, execs, target_profile="seeded")
            seeded_cards.append(card)

        agg_seeded = evaluator.aggregate_repeated_runs(seeded_cards)
        store.save_evaluation(agg_seeded)
        results_summary["seeded_aggregate"] = agg_seeded.model_dump(mode="json")

        # 2. Clean Control API Run (False-Positive Rate measurement)
        orch_clean = AutonomousAPIOrchestrator(store=store)
        clean_cfg = RunConfig(
            target_base_url="http://127.0.0.1:8211",
            mode=TestingMode.EXPLORATORY,
            provider=ProviderKind.DETERMINISTIC,
            environment="benchmark-clean",
            allowed_hosts=["127.0.0.1", "localhost"],
            max_requests=220,
            rate_limit_rps=100.0,
            credentials={
                "dispatcher": {"email": "dispatcher@swiftroute.test", "password": "dispatch123"},
                "customer_a": {"email": "customer_a@acme.test", "password": "acme123"},
            },
            run_schemathesis=True,
        )
        clean_sum, clean_findings, clean_execs = await orch_clean.run(clean_cfg)
        clean_card = evaluator.score_run(
            clean_sum, clean_findings, store.get_endpoints(clean_sum.run_id), clean_execs, target_profile="clean"
        )
        store.save_evaluation(clean_card)
        results_summary["clean_control"] = clean_card.model_dump(mode="json")

        # 3. Real Grafana k6 Performance Engineering Runs (Clean Baseline vs Seeded Load/Stress/Spike)
        perf_policy = SafetyPolicy(allowed_hosts=["127.0.0.1", "localhost"])
        perf_engine = PerformanceEngine(policy=perf_policy)
        thr = PerformanceThreshold(max_p95_ms=150.0, max_p99_ms=300.0, max_error_rate=0.01, min_throughput_rps=5.0)

        perf_clean_base = await perf_engine.run_profile(
            run_id=clean_sum.run_id,
            target_base_url="http://127.0.0.1:8211",
            endpoint="/api/v1/routes",
            profile="baseline",
            vus=4,
            duration_seconds=3,
            thresholds=thr,
        )
        store.save_performance_run(perf_clean_base)

        perf_seeded_load = await perf_engine.run_profile(
            run_id=primary_seeded_run_id,
            target_base_url="http://127.0.0.1:8210",
            endpoint="/api/v1/routes",
            profile="load",
            vus=6,
            duration_seconds=4,
            thresholds=thr,
            baseline_result=perf_clean_base,
        )
        store.save_performance_run(perf_seeded_load)

        perf_seeded_spike = await perf_engine.run_profile(
            run_id=primary_seeded_run_id,
            target_base_url="http://127.0.0.1:8210",
            endpoint="/api/v1/routes",
            profile="spike",
            vus=10,
            duration_seconds=4,
            thresholds=thr,
            baseline_result=perf_clean_base,
        )
        store.save_performance_run(perf_seeded_spike)
        results_summary["performance"] = {
            "clean_baseline": perf_clean_base.model_dump(mode="json"),
            "seeded_load": perf_seeded_load.model_dump(mode="json"),
            "seeded_spike": perf_seeded_spike.model_dump(mode="json"),
        }

        # 4. Real oasdiff + Runtime Migration Parity Comparison (Legacy v1 vs Replacement v2)
        async with httpx.AsyncClient(timeout=10.0) as hc:
            tok_v1 = (
                await hc.post("http://127.0.0.1:8212/api/v1/auth/login", json={"email": "dispatcher@swiftroute.test", "password": "dispatch123"})
            ).json()["access_token"]
            tok_v2 = (
                await hc.post("http://127.0.0.1:8213/api/v1/auth/login", json={"email": "dispatcher@swiftroute.test", "password": "dispatch123"})
            ).json()["access_token"]

        mig_comp = MigrationParityComparator(policy=perf_policy)
        mig_res = await mig_comp.compare(
            run_id=primary_seeded_run_id,
            legacy_base_url="http://127.0.0.1:8212",
            replacement_base_url="http://127.0.0.1:8213",
            requests_to_compare=[
                {"method": "GET", "path": "/health"},
                {"method": "GET", "path": "/api/v1/shipments/SHP-1001"},
                {"method": "GET", "path": "/api/v1/tracking/SR10000001"},
                {
                    "method": "POST",
                    "path": "/api/v1/billing/quote",
                    "body": {"weight_kg": 10.0, "origin_country": "US", "destination_country": "GB", "service_level": "EXPRESS"},
                },
                {
                    "method": "POST",
                    "path": "/api/v1/international/customs",
                    "body": {"shipment_id": "SHP-1005", "hs_code": "847130", "declared_value_cents": 50000, "destination_country": "GB"},
                },
            ],
            auth_headers_legacy={"Authorization": f"Bearer {tok_v1}"},
            auth_headers_replacement={"Authorization": f"Bearer {tok_v2}"},
        )
        store.save_migration_comparison(mig_res)
        results_summary["migration"] = mig_res.model_dump(mode="json")

        # 5. Blind Read-Only External Public Testing API Evaluation (JSONPlaceholder)
        try:
            orch_pub = AutonomousAPIOrchestrator(store=store)
            pub_cfg = RunConfig(
                target_base_url="https://jsonplaceholder.typicode.com",
                mode=TestingMode.SMOKE,
                provider=ProviderKind.DETERMINISTIC,
                environment="public-testing-api",
                allowed_hosts=["jsonplaceholder.typicode.com"],
                read_only=True,
                allow_destructive=False,
                max_requests=15,
                rate_limit_rps=5.0,
                response_time_threshold_ms=2500.0,
                run_schemathesis=False,
                manual_endpoints=[
                    {"method": "GET", "path": "/posts/1", "summary": "Get single public post"},
                    {"method": "GET", "path": "/users/1", "summary": "Get single public user"},
                    {"method": "GET", "path": "/todos/1", "summary": "Get single public todo"},
                ],
            )
            pub_sum, pub_findings, _ = await orch_pub.run(pub_cfg)
            results_summary["public_api_blind"] = {
                "target": "https://jsonplaceholder.typicode.com",
                "status": pub_sum.status.value,
                "endpoints_tested": pub_sum.endpoints_tested,
                "total_requests": pub_sum.total_requests,
                "pass_rate": pub_sum.pass_rate,
                "confirmed_defects": pub_sum.confirmed_defects,
                "duration_seconds": pub_sum.duration_seconds,
            }
        except Exception as pub_err:
            results_summary["public_api_blind"] = {"status": "skipped", "reason": str(pub_err)}

        # Write Markdown Benchmark Report with 100% actual measured numbers
        _write_benchmark_markdown(results_summary, Path("BENCHMARK_RESULTS.md"))
        Path("data/benchmark_summary.json").write_text(json.dumps(results_summary, indent=2), encoding="utf-8")
        return results_summary
    finally:
        _stop_server(srv_seeded, t_seeded)
        _stop_server(srv_clean, t_clean)
        _stop_server(srv_v1, t_v1)
        _stop_server(srv_v2, t_v2)
        store.close()


def _write_benchmark_markdown(data: dict, output_path: Path) -> None:
    s = data["seeded_aggregate"]
    c = data["clean_control"]
    pb = data["performance"]["clean_baseline"]
    pl = data["performance"]["seeded_load"]
    ps = data["performance"]["seeded_spike"]
    m = data["migration"]
    pub = data.get("public_api_blind", {})

    md = f"""# Actual Live Benchmark Results

> All numbers below were measured directly by `scripts/run_benchmarks.py` against live local HTTP servers (`uvicorn`), Grafana `k6`, and `oasdiff`. Zero metrics are fabricated or simulated.

## 1. Functional & Security Detection (3 Repeated Runs — Seeded vs Clean Logistics API)

| Metric | Seeded Logistics API (3-Run Mean) | Clean Control API (1 Run) | Target Goal |
|---|---:|---:|---:|
| Provider | `{s['provider']}` | `{c['provider']}` | Baseline |
| Seeded Defects Detected | **{s['seeded_detected']} / {s['seeded_total']}** | N/A (0 seeded) | >= 12 / 15 |
| Detection Rate (Recall) | **{s['detection_rate']}%** ({s['recall']}) | N/A | >= 80% |
| False Positives | **{s['false_positives']}** | **{c['false_positives']}** | 0 |
| Precision | **{s['precision'] * 100:.1f}%** | **{c['precision'] * 100:.1f}%** | >= 90% |
| F1 Score | **{s['f1_score']:.4f}** | N/A | >= 0.85 |
| Repeated-Run Std Dev | **{s['consistency_std_dev']}%** | — | Low variance |
| Endpoint Coverage | {s['endpoint_coverage']}% | {c['endpoint_coverage']}% | High |
| HTTP Method Coverage | {s['method_coverage']}% | {c['method_coverage']}% | High |
| Avg Total Requests | {s['total_requests']} | {c['total_requests']} | <= 220 |
| Duplicate Requests | {s['duplicate_requests']} | {c['duplicate_requests']} | Minimal |
| Avg Execution Time | {s['execution_time_s']}s | {c['execution_time_s']}s | Fast |
| Tokens / Estimated AI Cost | {s['tokens_used']} / \\${s['estimated_cost_usd']:.4f} | {c['tokens_used']} / \\${c['estimated_cost_usd']:.4f} | Minimal |

- **Detected Defect IDs:** `{', '.join(s['detected_defect_ids'])}`
- **Missed Defect IDs:** `{', '.join(s['missed_defect_ids']) or 'None (100% detection)'}`

## 2. Performance Engineering (`{pl['engine']}`)

| Profile | Target | VUs | Requests | Throughput (RPS) | P50 (ms) | P95 (ms) | P99 (ms) | Error Rate | Thresholds | Regression |
|---|---|---:|---:|---:|---:|---:|---:|---:|---|---|
| `baseline` | Clean `/api/v1/routes` | {pb['vus']} | {pb['total_requests']} | {pb['throughput_rps']} | {pb['p50_ms']} | {pb['p95_ms']} | {pb['p99_ms']} | {pb['error_rate']*100:.2f}% | {'PASS' if pb['thresholds_passed'] else 'FAIL'} | Baseline |
| `load` | Seeded `/api/v1/routes` | {pl['vus']} | {pl['total_requests']} | {pl['throughput_rps']} | {pl['p50_ms']} | {pl['p95_ms']} | {pl['p99_ms']} | {pl['error_rate']*100:.2f}% | {'PASS' if pl['thresholds_passed'] else 'FAIL'} | {'YES (+' + str(pl['baseline_delta_pct']) + '%)' if pl['regression_detected'] else 'No'} |
| `spike` | Seeded `/api/v1/routes` | {ps['vus']} | {ps['total_requests']} | {ps['throughput_rps']} | {ps['p50_ms']} | {ps['p95_ms']} | {ps['p99_ms']} | {ps['error_rate']*100:.2f}% | {'PASS' if ps['thresholds_passed'] else 'FAIL'} | {'YES (+' + str(ps['baseline_delta_pct']) + '%)' if ps['regression_detected'] else 'No'} |

## 3. API Migration & Response Parity (`{m['spec_diff_engine']}` + Runtime Comparator)

- **Legacy Base URL:** `{m['legacy_base_url']}`
- **Replacement Base URL:** `{m['replacement_base_url']}`
- **Spec Breaking Changes Detected (`{m['spec_diff_engine']}`):** {len(m['breaking_changes'])}
- **Runtime Parity Pass Rate:** {m['parity_pass_rate']}% across {len(m['runtime_comparisons'])} equivalent requests
- **Excluded Dynamic Fields:** `{', '.join(m['excluded_fields'])}`

## 4. Blind Read-Only Public Testing API Validation

- **Target:** `{pub.get('target', 'N/A')}`
- **Status:** `{pub.get('status', 'N/A')}` | **Endpoints Tested:** {pub.get('endpoints_tested', 0)} | **Pass Rate:** {pub.get('pass_rate', 0)}% | **False-Positive Confirmed Defects:** {pub.get('confirmed_defects', 0)} | **Duration:** {pub.get('duration_seconds', 0)}s

## 5. Multi-Provider Cost & Live Provider Note

No paid AI API keys (`GEMINI_API_KEY`, `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`) or local Ollama models were configured in this environment, so live LLM benchmarks were **not** run and are **not** simulated. The multi-provider layer (`GeminiProvider` via Google ADK, `AnthropicProvider`, `OpenAIProvider`, `OllamaProvider`) is fully wired, unit-tested, and ready to execute live provider comparisons immediately once credentials are supplied in `.env`.
"""
    output_path.write_text(md, encoding="utf-8")


if __name__ == "__main__":
    summary = asyncio.run(run_all_benchmarks())
    print(json.dumps({
        "seeded_detection_rate": summary["seeded_aggregate"]["detection_rate"],
        "seeded_detected": summary["seeded_aggregate"]["seeded_detected"],
        "seeded_total": summary["seeded_aggregate"]["seeded_total"],
        "seeded_precision": summary["seeded_aggregate"]["precision"],
        "seeded_f1": summary["seeded_aggregate"]["f1_score"],
        "clean_false_positives": summary["clean_control"]["false_positives"],
        "k6_engine": summary["performance"]["seeded_load"]["engine"],
        "k6_clean_p95_ms": summary["performance"]["clean_baseline"]["p95_ms"],
        "k6_seeded_p95_ms": summary["performance"]["seeded_load"]["p95_ms"],
        "oasdiff_engine": summary["migration"]["spec_diff_engine"],
        "oasdiff_breaking": len(summary["migration"]["breaking_changes"]),
        "parity_pass_rate": summary["migration"]["parity_pass_rate"],
        "public_api": summary["public_api_blind"],
    }, indent=2))
