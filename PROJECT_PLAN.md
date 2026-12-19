# Project Plan: AI API Quality & Performance Engineering Agent

## 1. Vision & Scope

Build a production-quality, portfolio-ready **AI API Quality & Performance Engineering Agent** that autonomously discovers, tests, validates, profiles, compares, and reports defects and performance regressions in REST APIs — converting verified exploratory findings into zero-AI Playwright TypeScript regression suites.

This project is an independent, separate Git repository located outside the existing `ai-exploratory-qa-agent` project (which remains completely unmodified).

---

## 2. System Architecture

```mermaid
flowchart TB
    subgraph Inputs["Inputs & Targets"]
        OAS["OpenAPI / Swagger Specs"]
        PM["Postman Collections"]
        MAN["Manual Endpoints"]
        ENV["Target API(s) + Migration Pair"]
    end

    subgraph Safety["Safety, Policy & Budget Layer (Code-Enforced)"]
        ALLOW["Host Allowlist & Scope Guard"]
        MUT["Read-Only & Destructive Approval Gate"]
        RATE["Rate Limiter & Concurrency Cap"]
        REDACT["Secret Redaction & Audit Log"]
        BUDGET["Request / Time / Cost Reservation Ledger"]
    end

    subgraph Agents["Multi-Agent Core (Google ADK + Multi-Provider Abstraction)"]
        DISC["API Discovery Agent\n(OpenAPI, Postman, Deps)"]
        PLAN["Test Planning Agent\n(Risk-Based Matrix + OWASP)"]
        EXEC["API Execution Agent\n(Auth, Chaining, Memory, OTel traceparent)"]
        VAL["Validation Agent\n(Deterministic Oracles + Schemathesis)"]
        INV["Defect Investigation Agent\n(Repro, Dedupe, Evidence, Severity)"]
        REG["Regression Generation Agent\n(Playwright TS + ApiClient)"]
    end

    subgraph Engines["Specialized Engineering Engines"]
        PERF["Performance Engine\n(Grafana k6 CLI + Baseline/Load/Stress/Spike/Endurance)"]
        MIG["Migration & Parity Engine\n(oasdiff Spec Diff + Runtime Parity Comparator)"]
        OTEL["OpenTelemetry Correlator\n(Trace & Span Verification)"]
    end

    subgraph Data["Persistence & Reporting"]
        DB[("SQLite Execution Store")]
        REP["Unified Report Exporter\n(HTML, PDF, JSON, CSV, MD, Jira)"]
    end

    subgraph UI["Enterprise Dashboard & CI"]
        NEXT["Next.js + Tailwind Dashboard\n(Overview, Live, Explorer, Defects, Regression, Perf, Migration, Benchmarks)"]
        CI["GitHub Actions CI/CD"]
    end

    subgraph Isolated["Strictly Isolated Benchmark & Evaluator"]
        LOGAPI["FastAPI Logistics Benchmark API\n(Seeded 15 Defects / Clean / v1 & v2)"]
        EVAL["Independent Evaluator\n(Precision, Recall, F1, Cost/Defect)"]
    end

    Inputs --> DISC
    DISC --> PLAN --> EXEC
    EXEC --> Safety --> ENV
    EXEC --> VAL --> INV
    INV --> REG
    EXEC --> OTEL
    ENV --> PERF
    ENV --> MIG
    INV --> DB
    PERF --> DB
    MIG --> DB
    DB --> REP
    DB --> NEXT
    REG --> CI
    LOGAPI -. "Black-box HTTP only" .- EXEC
    DB -. "Run results" .-> EVAL
```

---

## 3. Component Boundaries & Isolation Rules

Enforced automatically via `tests/test_architecture.py`:

| Package | Allowed Imports | Prohibited Imports |
|---|---|---|
| `src/api_qa_agent/core/` | Standard library, `httpx`, `pydantic`, `jsonschema`, `schemathesis`, `opentelemetry`, `sqlite3` | `evaluator`, `benchmark_api` |
| `src/api_qa_agent/agents/` | `core`, `providers`, `google.adk` | `evaluator`, `benchmark_api` |
| `src/api_qa_agent/providers/` | `core`, provider SDKs (`google-genai`, `anthropic`, `openai`, `httpx`) | `evaluator`, `benchmark_api` |
| `src/api_qa_agent/performance/` | `core`, `k6` CLI subprocess | `evaluator`, `benchmark_api` |
| `src/api_qa_agent/migration/` | `core`, `oasdiff` CLI subprocess | `evaluator`, `benchmark_api` |
| `src/api_qa_agent/reporting/` | `core`, `jinja2`, `reportlab`/Playwright PDF | `evaluator`, `benchmark_api` |
| `src/api_qa_agent/server/` | `core`, `agents`, `performance`, `migration`, `reporting`, `fastapi` | `evaluator`, `benchmark_api` |
| `benchmark_api/` | `fastapi`, `pydantic`, `opentelemetry` | `src/api_qa_agent`, `evaluator` |
| `evaluator/` | `src/api_qa_agent/core/models` (read-only), `evaluator/ground_truth` | Never imported by agent/server/dashboard |

---

## 4. Canonical Data Models

1. **`EndpointSpec`**: `id`, `method`, `path`, `summary`, `tags`, `auth_required`, `auth_scopes`, `path_params`, `query_params`, `headers`, `request_schema`, `response_schemas`, `dependencies`, `risk_score`, `is_destructive`, `source` (`openapi` | `postman` | `manual`).
2. **`TestScenario`**: `id`, `endpoint_id`, `category` (positive, negative, boundary, missing_field, invalid_type, null_empty, invalid_id, auth_fail, authz_fail, duplicate, idempotency, pagination, filtering, sorting, schema, business_logic, consistency, rate_limit, performance, version_compat, owasp_security, workflow), `priority`, `risk_score`, `steps`, `expected_status`, `expected_rules`.
3. **`HttpExecutionRecord`**: `id`, `run_id`, `scenario_id`, `trace_id`, `method`, `url`, `sanitized_request_headers`, `sanitized_request_body`, `status_code`, `sanitized_response_headers`, `sanitized_response_body`, `latency_ms`, `timestamp_utc`, `validation_results`, `otel_spans`.
4. **`DefectFinding`**: `defect_id`, `run_id`, `fingerprint`, `title`, `category`, `owasp_category`, `severity` (`critical` | `high` | `medium` | `low`), `confidence` (`high` | `medium` | `low`), `classification` (`confirmed` | `suspected` | `needs_clarification`), `evidence_strength` (`strong` | `moderate` | `weak`), `expectation_source` (`explicit_spec` | `business_invariant` | `inferred`), `endpoint`, `method`, `environment`, `preconditions`, `reproduction_steps`, `sanitized_request`, `sanitized_response`, `expected_result`, `actual_result`, `business_impact`, `supporting_evidence`, `reproduction_status` (`reproduced` | `not_reproduced` | `unsafe_to_reproduce`), `retest_status`, `suggested_investigation`, `trace_id`, `generated_test_path`, `occurrences`.
5. **`PerformanceRunResult`**: `id`, `run_id`, `profile` (`baseline` | `load` | `stress` | `spike` | `endurance`), `engine` (`k6` | `python_async`), `target_url`, `vus`, `duration_seconds`, `total_requests`, `throughput_rps`, `error_rate`, `p50_ms`, `p95_ms`, `p99_ms`, `thresholds_passed`, `threshold_details`, `regression_detected`, `baseline_delta_pct`.
6. **`MigrationComparisonResult`**: `id`, `run_id`, `legacy_base_url`, `replacement_base_url`, `oasdiff_breaking_changes`, `oasdiff_non_breaking_changes`, `runtime_comparisons`, `parity_pass_rate`, `latency_delta_ms`, `excluded_fields`.
7. **`EvaluationScorecard`**: `eval_id`, `provider`, `target_profile`, `runs_count`, `confirmed_defects`, `seeded_total`, `seeded_detected`, `detection_rate`, `false_positives`, `precision`, `recall`, `f1_score`, `endpoint_coverage`, `method_coverage`, `scenario_coverage`, `total_requests`, `duplicate_requests`, `execution_time_s`, `tokens_used`, `estimated_cost_usd`, `cost_per_confirmed_defect`, `regression_gen_success`, `regression_pass_rate`.

---

## 5. Logistics & Package Delivery Benchmark API (`benchmark_api/`)

Domain endpoints:
- `POST /api/v1/auth/login`, `GET /api/v1/auth/me`
- `POST /api/v1/shipments`, `GET /api/v1/shipments`, `GET /api/v1/shipments/{id}`, `PATCH /api/v1/shipments/{id}`, `DELETE /api/v1/shipments/{id}`
- `GET /api/v1/tracking/{tracking_number}`
- `POST /api/v1/shipments/{id}/status` (delivery status transitions)
- `POST /api/v1/shipments/{id}/assign-driver`, `GET /api/v1/drivers`
- `GET /api/v1/routes`, `POST /api/v1/routes/optimize`
- `POST /api/v1/geofences/check`
- `POST /api/v1/addresses/validate`
- `POST /api/v1/billing/quote`, `GET /api/v1/billing/invoices/{shipment_id}`
- `POST /api/v1/shipments/{id}/pod` (proof of delivery)
- `GET /api/v1/notifications`, `POST /api/v1/notifications/dispatch`
- `POST /api/v1/international/customs`
- `GET /_telemetry/traces/{trace_id}` (simulated OTel trace collector endpoint)

### 15 Seeded Enterprise Defects (Isolated in `benchmark_api/fault_config.py` & `evaluator/ground_truth.py`):
1. **DEF-01**: UTC vs local timezone inconsistency in delivery timestamps (tracking returns naive/offset-shifted local timestamp violating ISO-8601 UTC contract & causing delivery timestamp before pickup timestamp).
2. **DEF-02**: Invalid delivery status state transition accepted (`DELIVERED` -> `IN_TRANSIT` or `CREATED` -> `DELIVERED` bypassing `PICKED_UP`/`OUT_FOR_DELIVERY`).
3. **DEF-03**: Duplicate shipment creation on repeated `Idempotency-Key` (creates duplicate records instead of returning idempotent original).
4. **DEF-04**: Missing downstream persistence / notification record despite `200 OK` on notification dispatch (and OTel span records downstream write failure).
5. **DEF-05**: Incorrect billing calculation (weight surcharge / international fuel multiplier miscalculated relative to documented formula and line items sum).
6. **DEF-06**: Geofencing boundary failure (coordinates outside polygon/radius incorrectly marked `inside_zone: true` on boundary/negative longitudes).
7. **DEF-07**: API version incompatibility (`X-API-Version: 2025-01` vs `2026-01` breaks field naming contract / returns 500 or wrong schema).
8. **DEF-08**: Response parity failure during gateway migration (v2 replacement drops `customs_duty_cents` / alters status codes & currency formatting compared to legacy v1).
9. **DEF-09**: Missing authorization enforcement (BOLA / IDOR — standard `customer` token can access/modify another tenant's shipment or assign drivers restricted to `dispatcher`/`admin` role).
10. **DEF-10**: Invalid payload acceptance (negative package weight / empty recipient postal code accepted with `201 Created` instead of `422`/`400`).
11. **DEF-11**: Data persistence failure (`POST /api/v1/shipments/{id}/pod` returns `201 Created`, but subsequent `GET /api/v1/shipments/{id}` shows `pod_recorded: false` and `pod` is `null`).
12. **DEF-12**: Incorrect pagination & sorting (`GET /api/v1/shipments?page=2&limit=2&sort=created_at&order=desc` returns overlapping/unsorted items and incorrect `total_pages`).
13. **DEF-13**: Broken filtering (`GET /api/v1/shipments?status=DELIVERED` returns shipments with other statuses).
14. **DEF-14**: Response schema contract mismatch (`GET /api/v1/tracking/{tracking_number}` returns `weight_kg` as string instead of number and omits required `current_hub` field).
15. **DEF-15**: Performance degradation under controlled load (artificial lock contention / N+1 delay on `GET /api/v1/routes` under concurrent load causing P95 > threshold).

Plus:
- **Clean Mode (`BENCHMARK_MODE=clean`)**: All 15 defects disabled — used strictly to measure False Positive Rate.
- **Migration Pair (`legacy-v1` vs `v2-migration`)**: Used for `oasdiff` OpenAPI breaking-change detection and runtime response parity testing.

---

## 6. Security & Safety Controls

- **Host Allowlist**: Rejects any URL whose hostname is not explicitly allowlisted (default: `localhost`, `127.0.0.1`). Prevents SSRF & unauthorized external testing.
- **Read-Only Mode**: Blocks all `POST`, `PUT`, `PATCH`, `DELETE` requests unless explicitly disabled.
- **Destructive-Request Approval Gate**: `DELETE` and destructive mutations require explicit approval flag (`allow_destructive=True`).
- **Rate Limiting & Concurrency Caps**: Token-bucket rate limiter + semaphore concurrency cap + k6 max-VU/duration safety caps.
- **Execution Budgets**: Hard caps on `max_requests`, `max_time_seconds`, `max_cost_usd` with pre-flight reservation ledger.
- **Secret Redaction**: Strips `Authorization`, `Cookie`, `X-API-Key`, JWT tokens, and configured credential values from all persisted logs, DB rows, reports, and dashboard responses.
- **Emergency Stop**: Cancellation token / API endpoint `POST /api/runs/{run_id}/stop` halts active execution immediately and cleanly persists partial progress.
- **Audit Logging**: Immutable SQLite audit log recording every policy decision, blocked request, and run lifecycle event.

---

## 7. Implementation Roadmap

- **Phase 1 — Research & Architecture**: Environment inspection, 8-repo evaluation, existing QA agent review, Git initialization, `PROJECT_PLAN.md`, `DECISIONS.md`, `PROGRESS.md`, `README.md`.
- **Phase 2 — Deterministic API Testing Engine & Logistics Benchmark API**: FastAPI Logistics API (seeded/clean/v1/v2 + OTel), Discovery Agent (OpenAPI/Postman/manual), Policy & Safety Layer, HTTP Execution Agent, Validation Agent (oracles + Schemathesis), SQLite persistence, unit & integration tests, architecture isolation test.
- **Phase 3 — Autonomous AI Agent**: Multi-provider layer (Gemini/ADK, Claude, OpenAI, Ollama, Deterministic) + Budget Ledger, Risk-Based Test Planning Agent, Compact Execution Memory, Defect Investigation Agent (repro, dedupe, evidence scoring, classification), OWASP API Top 10 checks.
- **Phase 4 — Evaluation, Performance (k6) & Migration (oasdiff)**: Independent Evaluator, Grafana k6 performance runner (baseline/load/stress/spike/endurance), oasdiff + runtime parity migration engine, real benchmark runs (seeded vs clean, repeated runs, deterministic baseline, external public test API evaluation).
- **Phase 5 — Regression Generation & CI/CD**: Playwright TypeScript Regression Generator (`ApiClient`, `AuthHelper`, typed specs), live execution of generated regression tests (zero AI), GitHub Actions workflow, Docker configuration.
- **Phase 6 — Enterprise Dashboard & Reporting**: Next.js + Tailwind dashboard (Overview, Live Execution SSE, API Explorer, Defect Center, Regression Suite, Performance Engineering, Migration Parity, AI Benchmarking) + 6-format report exporter (HTML, PDF, JSON, CSV, Markdown, Jira).
- **Phase 7 — Final QA & Portfolio Polish**: Full automated test suite, fault-injection/recovery tests (provider failure, budget limit, secret redaction, malformed OpenAPI, dedupe), Playwright verification, dashboard screenshots, walkthrough & final README with real metrics.
