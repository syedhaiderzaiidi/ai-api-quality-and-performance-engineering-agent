# Demonstration Walkthrough (`DEMO_WALKTHROUGH.md`)

A 5-minute executive & engineering demo guide for the **AI API Quality & Performance Engineering Agent**.

## Step 1 — Show Strict Architecture & Safety Guarantees (30s)
Run the automated test suite including the architecture boundary guard:
```bash
.venv/Scripts/pytest -v
```
Highlight `tests/test_architecture.py` (proving the agent never imports `benchmark_api` or `evaluator`) and `tests/test_policy_and_budget.py` (host allowlist, read-only mode, destructive DELETE gate, secret redaction, budget ledger, emergency stop).

## Step 2 — Run Live Autonomous Discovery, k6 Performance & oasdiff Migration Benchmarks (60s)
```bash
.venv/Scripts/python scripts/run_benchmarks.py
```
Point out:
- **15 / 15 seeded logistics defects** discovered blindly across 3 repeated runs (`100%` precision, `0` false positives, `0.0%` variance).
- **0 false positives** on the clean control API and **0 false positives** on the read-only public testing API (`jsonplaceholder.typicode.com`).
- **Grafana k6** detecting real P95 latency regression (`7.16ms` clean baseline vs `1717.51ms` seeded lock contention).
- **oasdiff** flagging `GET /api/v1/drivers` removal as a breaking OpenAPI change alongside runtime payload parity drift on `/api/v1/international/customs`.

## Step 3 — Walk Through the Enterprise Dashboard (2 min)
Start the Control Plane (`port 8100`) and Dashboard (`port 3050`), open `http://localhost:3050`:
1. **Overview**: Executive KPIs, severity & category charts, SQLite run history.
2. **Defect Center**: Expand a defect (e.g., `POST /api/v1/notifications/dispatch` silent downstream failure correlated via OpenTelemetry trace ID, or OWASP API5 BFLA on `assign-driver`). Show sanitized `Authorization: [REDACTED]` headers, retest status dropdown, and download **HTML / PDF / Jira JSON** reports.
3. **Performance (k6)** & **Migration (oasdiff)**: Show latency percentile comparison charts and OpenAPI breaking changes + runtime parity matrix.
4. **Live Execution**: Trigger an on-demand smoke/exploratory run with live SSE streaming and demonstrate the **Emergency Stop** button.

## Step 4 — Execute Zero-AI Playwright Regression Suite (60s)
```bash
.venv/Scripts/python scripts/verify_regression.py
```
Demonstrate that exploratory AI/agent discoveries compile into deterministic **Playwright TypeScript** tests that run in **<1 second at \$0.00 AI cost** (`24/24 passed` on fixed build, catching `17/18` defect guards on buggy build).
