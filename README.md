# Syed's API Quality & Perf Agent

[![CI](https://img.shields.io/badge/CI-GitHub%20Actions-2088FF?logo=github-actions&logoColor=white)](.github/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)](pyproject.toml)
[![TypeScript](https://img.shields.io/badge/TypeScript-Playwright%20%2B%20Next.js-3178C6?logo=typescript&logoColor=white)](dashboard/package.json)
[![Deterministic Verdicts](https://img.shields.io/badge/Verdicts-Deterministic%20Oracles-10B981)](DECISIONS.md)
[![M8ven Score](https://m8ven.ai/badge/mcp/syedhaiderzaiidi-ai-api-quality-and-performance-engineering-agent-sdyvg3?v=9358d9a440cd8d91864c92ec315d68f5&variant=verified)](https://m8ven.ai/mcp/syedhaiderzaiidi-ai-api-quality-and-performance-engineering-agent-sdyvg3?s=readme)

An autonomous, prototype-stage **AI API Quality, Security, Migration & Performance Engineering Agent** (`Syed's API Quality & Perf Agent`) that discovers REST APIs, plans risk-based test strategies, executes multi-step authenticated workflows, correlates OpenTelemetry traces, profiles latency with Grafana `k6`, detects OpenAPI breaking changes and runtime parity drift with `oasdiff`, and compiles confirmed findings into zero-AI **Playwright TypeScript** regression suites.

> **Engineering Principle:** AI assists with exploratory planning and root-cause analysis; **deterministic code oracles, Schemathesis, Grafana k6, and oasdiff issue every pass/fail verdict.** A `200 OK` response is never assumed to be a passing test.

---

## System Architecture

```mermaid
flowchart TB
    subgraph Targets["Authorized Targets"]
        OAS["OpenAPI 3.x / Swagger / Postman / Manual"]
        API["Target REST API(s)"]
    end

    subgraph Guardrails["Code-Enforced Safety & Budgets"]
        POL["Host Allowlist · Read-Only · Destructive Gate"]
        BUD["Request / Time / Concurrency / Cost Ledger"]
        RED["Secret Redaction · Emergency Stop · Audit Log"]
    end

    subgraph Core["Autonomous Multi-Agent Core (Python + Google ADK)"]
        DISC["API Discovery Agent"]
        PLAN["Risk-Based Test Planner (OWASP + 20 Categories)"]
        EXEC["API Execution Agent (Auth, Chaining, OTel traceparent)"]
        VAL["Deterministic Validation Agent + Schemathesis"]
        INV["Defect Investigation Agent (Repro, Dedupe, Evidence)"]
        REG["Playwright TS Regression Generator (Zero AI)"]
    end

    subgraph Specialty["Performance, Migration & Observability"]
        K6["Grafana k6 Performance Engine"]
        DIFF["oasdiff + Runtime Parity Comparator"]
        OTEL["OpenTelemetry Span Correlator"]
    end

    subgraph Platform["Persistence, Exports & Enterprise UI"]
        DB[("SQLite Store")]
        EXP["6-Format Exporter (HTML, PDF, JSON, CSV, MD, Jira)"]
        UI["Next.js + Tailwind Enterprise Dashboard"]
    end

    OAS --> DISC --> PLAN --> EXEC
    EXEC --> Guardrails --> API
    EXEC --> VAL --> INV --> REG
    EXEC --> OTEL
    API --> K6
    API --> DIFF
    INV --> DB
    K6 --> DB
    DIFF --> DB
    DB --> EXP
    DB --> UI
```

See [PROJECT_PLAN.md](PROJECT_PLAN.md) and [DECISIONS.md](DECISIONS.md) for the complete 8-repository open-source evaluation (`google/adk-python`, `schemathesis`, `grafana/k6`, `oasdiff`, `opentelemetry-demo`, `fastapi`, `playwright`, and `e2e-inc/scout`) and Architecture Decision Records.

---

## Actual Measured Benchmark Results

All results below were measured live by [`scripts/run_benchmarks.py`](scripts/run_benchmarks.py) and [`scripts/verify_regression.py`](scripts/verify_regression.py) against isolated local FastAPI Logistics & Package Delivery servers (`seeded`, `clean`, `legacy_v1`, `v2_migration`) with strict ground-truth isolation enforced by [`tests/test_architecture.py`](tests/test_architecture.py).

### 1. Defect Detection & False-Positive Control (15 Seeded Enterprise Defects)

| Benchmark Target | Provider | Runs | Seeded Detected | Detection Rate (Recall) | False Positives | Precision | F1 Score | Std Dev | Avg Time | AI Cost |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **Logistics API (Seeded — 15 Defects)** | `deterministic` | 3 | **15 / 15** | **100.0%** | **0** | **100.0%** | **1.0000** | 0.0% | 7.92s | \$0.0000 |
| **Logistics API (Clean Control)** | `deterministic` | 1 | N/A | N/A | **0** | **100.0%** | N/A | — | 4.12s | \$0.0000 |
| **5 External Public APIs (Blind Read-Only)** | `deterministic` | 5 targets | N/A | N/A | **0 FP on 4/5 APIs** | See [EXTERNAL_VALIDATION.md](EXTERNAL_VALIDATION.md) | N/A | — | 12.95s total | \$0.0000 |

- **All 15 Seeded Defect Classes Detected:** UTC/local timezone drift (`DEF-01`), illegal delivery state transitions (`DEF-02`), broken `Idempotency-Key` deduplication (`DEF-03`), silent downstream notification failure behind `200 OK` correlated with OTel error spans (`DEF-04`), billing line-item arithmetic errors (`DEF-05`), geofencing negative-longitude boundary failures (`DEF-06`), `X-API-Version` backward incompatibility (`DEF-07`), v1/v2 customs migration parity drift (`DEF-08`), OWASP BOLA/BFLA missing authorization (`DEF-09`), negative weight / blank postal payload acceptance (`DEF-10`), proof-of-delivery persistence loss (`DEF-11`), pagination overlap & sorting failure (`DEF-12`), broken query filtering (`DEF-13`), OpenAPI response schema mismatch (`DEF-14`), and concurrent route-listing lock contention (`DEF-15`).

### 2. Performance Engineering (Live Grafana `k6 v2.4.0`)

| Profile | Target Endpoint | Engine | VUs | Total Reqs | Throughput (RPS) | P50 (ms) | P95 (ms) | P99 (ms) | Error Rate | Thresholds | Regression |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---|---|
| `baseline` | Clean `/api/v1/routes` | `k6` | 4 | 216 | 71.06 | 5.80 | **7.16** | 8.00 | 0.00% | **PASS** | Baseline |
| `load` | Seeded `/api/v1/routes` | `k6` | 6 | 21 | 3.78 | 1563.65 | **1717.51** | 1718.36 | 0.00% | **FAIL** | **YES** |
| `spike` | Seeded `/api/v1/routes` | `k6` | 10 | 37 | 5.55 | 296.03 | **2893.20** | 2894.17 | 0.00% | **FAIL** | **YES** |

### 3. API Migration & Response Parity (Live `oasdiff v1.46.0` + Runtime Comparator)

- **OpenAPI Breaking Changes Detected (`oasdiff`):** `1` (`GET /api/v1/drivers` removed without deprecation).
- **Runtime Parity Pass Rate:** `60.0%` across 5 equivalent cross-environment requests (flagged v2 customs status code change `201 -> 200`, dropped `customs_duty_cents`, and currency casing drift while excluding dynamic fields `clearance_id`, `shipment_id`, `tracking_number`, `created_at`, `updated_at`, `trace_id`).

### 4. Generated Zero-AI Playwright Regression Suite

- **Generated Artifacts:** `regression_suite/` (`playwright.config.ts`, reusable `ApiClient`, `AuthHelper`, `api-workflows.spec.ts`, `confirmed-defects.spec.ts`).
- **Clean Build Verification (`npx playwright test`, Zero AI):** **24 / 24 passed (`100.0%`) in `953ms`**.
- **Seeded Buggy Build Verification:** Caught **17 / 18** confirmed defect guards failing immediately on buggy code.

---

## Cost Analysis & Multi-Provider Support

The AI provider layer supports **5 modes** via `.env` without modifying the core engine:

| Provider | SDK / Engine | Cost Model | Pre-Flight Budget Reservation | Status in This Environment |
|---|---|---|---|---|
| `deterministic` | Built-in rule & oracle baseline | **\$0.00 / run** | N/A | Live benchmarked (**15/15 detection, 0 FP**) |
| `gemini` | `google-adk` + `google-genai` | ~\$0.15 / 1M in, \$0.60 / 1M out (`gemini-2.5-flash`) | Enforced via `BudgetState` | Wired & unit-tested (no key configured) |
| `anthropic` | `anthropic` SDK | ~\$3.00 / 1M in, \$15.00 / 1M out (`claude-sonnet-4`) | Enforced via `BudgetState` | Wired & unit-tested (no key configured) |
| `openai` | `openai` SDK | ~\$0.15 / 1M in, \$0.60 / 1M out (`gpt-4o-mini`) | Enforced via `BudgetState` | Wired & unit-tested (no key configured) |
| `ollama` | Local Ollama HTTP API | **\$0.00** (local compute) | Token tracking only | Wired & unit-tested (no local daemon) |

**Cost Optimization Strategy:** Use deterministic or low-cost Gemini Flash exploration once per feature release to discover edge cases, then execute the generated Playwright TypeScript regression suite in CI/CD on every pull request at **\$0.00 AI cost**.

---

## Enterprise Dashboard Screenshots

All dashboard screens are driven exclusively by real SQLite execution records and live FastAPI SSE streams (zero hardcoded metrics).

| Overview & Coverage Telemetry | Defect Center & 6-Format Exports |
|---|---|
| ![Overview](docs/screenshots/01-overview.png) | ![Defect Center](docs/screenshots/02-defect-center.png) |

| Grafana k6 Performance Engineering | oasdiff Migration & Parity |
|---|---|
| ![Performance k6](docs/screenshots/03-performance-k6.png) | ![Migration oasdiff](docs/screenshots/04-migration-oasdiff.png) |

| Zero-AI Playwright Regression Suite | Independent AI Benchmarking |
|---|---|
| ![Regression Suite](docs/screenshots/05-regression-suite.png) | ![AI Benchmarking](docs/screenshots/06-ai-benchmarking.png) |

---

## Installation & Quick Start

### Prerequisites
- Python 3.11+ (`uv` recommended)
- Node.js 20+ (`npm`)
- Optional external binaries: `k6` (Grafana k6) and `oasdiff` (auto-detected on `PATH` or `.tools/`; Python fallbacks activate automatically when absent)

### 1. Setup Backend & Run Tests
```bash
uv venv --python 3.13 .venv
uv pip install --python .venv/Scripts/python.exe -e ".[dev,providers]"   # Windows
# uv pip install --python .venv/bin/python -e ".[dev,providers]"        # macOS / Linux

# Run all 22 automated unit, integration, resilience & architecture isolation tests
.venv/Scripts/pytest -v
```

### 2. Run Live Benchmarks (Seeded, Clean, k6, oasdiff, Public API)
```bash
.venv/Scripts/python scripts/run_benchmarks.py
```

### 3. Run the Generated Zero-AI Playwright Regression Suite
```bash
.venv/Scripts/python scripts/verify_regression.py
# Or manually against any authorized target:
cd regression_suite && npm install
API_BASE_URL=http://127.0.0.1:8200 npx playwright test
```

### 4. Start the Control Plane API & Enterprise Dashboard
```bash
# Terminal 1: FastAPI Control Plane + SSE (port 8100)
.venv/Scripts/uvicorn api_qa_agent.server.app:app --host 127.0.0.1 --port 8100

# Terminal 2: Next.js Enterprise Dashboard (port 3050)
cd dashboard && npm install && npm run dev
```
Open **http://localhost:3050**.

### 5. Connect to Antigravity, Gemini CLI, Claude Code, ChatGPT, GitHub Copilot & Cursor (MCP + Skill)
This repository ships a universal **MCP Server** (`api-qa-mcp`, supporting both `stdio` and `streamable-http`) plus an installable **[SKILL.md](SKILL.md)** and **[.mcp.json](.mcp.json)**.
- Any user can tell their AI assistant: *"Test `http://localhost:8200`, focus on billing, and give me a fresh dashboard."*
- Every test run returns its own unique run-scoped dashboard URL (`http://localhost:3050/?run_id=<run_id>`, or `&isolated=1` for a strict single-run view).
- See **[docs/AI_INTEGRATIONS.md](docs/AI_INTEGRATIONS.md)** for copy-paste setup configs for **Google Antigravity, Gemini CLI, Claude Code / Desktop, ChatGPT / Codex CLI, GitHub Copilot (VS Code), Cursor, and Windsurf**.

### 6. Sample Exported Defect Reports
Ready-to-inspect sanitized exports generated directly from the live seeded benchmark run:
- [HTML Report](docs/sample_reports/report.html) | [PDF Report](docs/sample_reports/report.pdf) | [Markdown Report](docs/sample_reports/report.md) | [Jira JSON](docs/sample_reports/jira_issues.json) | [CSV](docs/sample_reports/defects.csv) | [JSON](docs/sample_reports/report.json)

---

## Known Limitations

1. **Live LLM Provider Benchmarks Not Executed Without Credentials:** Because no paid Gemini, Claude, OpenAI API keys or local Ollama models were present in this environment, live LLM comparisons were not run (and are never simulated). Supplying keys in `.env` enables live provider benchmarking immediately.
2. **Grafana `k6` AGPL-3.0 Licensing Boundary:** `k6` is invoked strictly as an unmodified external CLI subprocess; any hosted SaaS wrapper modifying `k6` internals would need to comply with AGPL-3.0.
3. **OpenTelemetry Collector Scope:** Local runs use an in-process OTel SDK span store (`/_telemetry/traces/{trace_id}`) rather than Docker Compose + Jaeger/Tempo due to Docker not being installed locally; production deployments can point `telemetry_base_url` to a Jaeger/Tempo query gateway.
4. **Domain-Specific Business Rules Without Specs:** Purely implicit business formulas that are neither expressed in OpenAPI schemas nor universal invariants (arithmetic sums, geospatial radii, chronological UTC timestamps, read-after-write consistency) require explicit requirement assertions or human clarification (`needs_clarification`).

---

## Companion Project — Full-Stack AI Quality Engineering Suite

This repository pairs with **[Syed's Exploratory QA Agent](https://github.com/syedhaiderzaiidi/ai-exploratory-qa-agent)** (TypeScript + Playwright + `axe-core`), sharing the same dark obsidian-navy control plane and deterministic-verdict architecture to cover end-to-end quality engineering across both layers:

| Layer | Repository | Focus |
|---|---|---|
| **Backend & API Quality / Performance** | **Syed's API Quality & Perf Agent** *(this repo)* | REST API discovery, OWASP security, contract testing (`Schemathesis`), load/spike/stress (`Grafana k6`), migration parity (`oasdiff`), OpenTelemetry tracing, Zero-AI Playwright API regressions, and Universal MCP Server. |
| **Frontend / Browser Exploratory QA** | **[Syed's Exploratory QA Agent](https://github.com/syedhaiderzaiidi/ai-exploratory-qa-agent)** | Browser-driven exploratory testing, deterministic visual/layout/money oracles, accessibility auditing (`axe-core`), fresh-session replay verification, risk-weighted trust gates, and hybrid Playwright reconciliation. |

---

## Future Improvement Roadmap

- **Live Multi-LLM Benchmark Suite:** Execute side-by-side 3-run comparisons across Gemini 2.5 Flash, Claude Sonnet 4, GPT-4o-mini, and local Llama/Qwen models via Ollama on unfamiliar third-party OpenAPI targets.
- **GraphQL & gRPC Support:** Extend the Discovery and Execution agents beyond REST/OpenAPI to GraphQL schemas and gRPC protobuf reflection.
- **Native OTLP / Jaeger / Grafana Tempo Adapter:** Query production staging trace backends directly to correlate multi-hop microservice failures across Kafka/SQS queues.
- **PR Comment Bot & Quality Gate Action:** Post summarized defect diffs, `oasdiff` breaking changes, and `k6` P95 latency deltas directly onto GitHub Pull Requests.

---

## License

Licensed under the [MIT License](LICENSE). Third-party external CLI tools (such as Grafana `k6`, licensed under AGPL-3.0) are invoked strictly as external unmodified binaries and are not bundled in this repository.
