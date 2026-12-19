# Architecture & Technology Decisions (`DECISIONS.md`)

**Project:** AI API Quality & Performance Engineering Agent  
**Date:** December 2026  

---

## 1. Open-Source Repository Evaluation Matrix

Every candidate repository was evaluated on licensing, commercial terms, maintenance activity, latest stable release, integration complexity, dependencies, reusable capabilities, and known limitations before finalizing the stack.

| Repository | License & Commercial Terms | Maintenance Activity | Latest Stable Release | Integration Complexity | Core Dependencies | Reusable Capabilities | Known Limitations | Decision |
|---|---|---|---|---|---|---|---|---|
| **google/adk-python** | **Apache 2.0** — Permissive, commercial-friendly | Very High (Google official team, active 2.x line) | **v2.17.0** | Medium (Python 3.11+, tool & runner abstractions) | `google-genai`, `pydantic`, `httpx`, `uvicorn` | Multi-agent orchestration (`LlmAgent`, `SequentialAgent`, `LoopAgent`), structured tool calling, session memory, native Gemini integration + multi-model adapter hooks | Gemini-first API; non-Gemini models require adapter/LiteLLM bridge; unnecessary overhead in pure deterministic baseline mode | **ADOPT** (Primary multi-agent orchestration layer behind our provider abstraction) |
| **schemathesis/schemathesis** | **MIT** — Permissive, commercial-friendly | Very High (rapid monthly releases) | **v4.36.3** | Low–Medium (Python API + CLI, ASGI & HTTP targets) | `hypothesis`, `jsonschema`, `httpx`, `openapi-core` | Automated OpenAPI 3.0/3.1/3.2 contract validation, property-based fuzzing, negative data generation, stateful link traversal | Cannot infer unstated business rules (e.g., billing formulas, timezone drift, cross-service persistence loss); stateful links need explicit OpenAPI links or orchestration | **ADOPT** (Contract testing mode + schema/edge-case engine) |
| **grafana/k6** | **AGPL-3.0** — **Copyleft warning**: modifying k6 or exposing it as a modified network service triggers AGPL source disclosure. Invoking unmodified k6 CLI as an external process avoids derivative work contamination. | Very High (Grafana Labs flagship) | **v2.4.0** | Low (standalone Go binary + JS scripts + JSON summary export) | None (single static binary) | Baseline, load, stress, spike, endurance testing; VU stages; P50/P95/P99 latency; throughput; error rates; threshold assertions; OpenTelemetry output | Requires external binary install; AGPL-3.0 requires strict subprocess boundary (no linking/forking) | **INTEGRATE** (External CLI subprocess with generated k6 JS scripts + Python async fallback when binary is absent) |
| **oasdiff/oasdiff** | **Apache 2.0** (open-source core) — Commercial-friendly | High (active Go releases) | **v1.45.0** | Low (single CLI binary, JSON/YAML/Markdown output) | None (single static binary) | OpenAPI spec diffing, changelog generation, breaking-change detection (200+ checks), deprecation tracking | Static specification comparison only — does not detect runtime payload parity bugs, behavioral drift, or performance regressions | **INTEGRATE** (External CLI subprocess for spec-level migration diffing + pure-Python structural diff fallback + runtime parity executor) |
| **open-telemetry/opentelemetry-demo** | **Apache 2.0** — Commercial-friendly | High (CNCF official demo) | **v3.2.0** | High (requires Docker Compose, 15+ polyglot microservices, 6+ GB RAM) | Docker Desktop / Compose, Collector, Jaeger, Prometheus | Realistic distributed trace propagation patterns, span correlation, failure injection ideas | Heavy local footprint; **Docker is not installed in this local environment**; overkill for reproducible unit/benchmark CI runs | **REJECT full stack / SELECTIVELY REUSE** OpenTelemetry SDK (`opentelemetry-api`, `opentelemetry-sdk`, `opentelemetry-instrumentation-fastapi`, W3C `traceparent` correlation + in-process trace collector) |
| **fastapi/fastapi** | **MIT** — Permissive, commercial-friendly | Very High | **v0.168.3** | Very Low (native Python async + Pydantic v2) | `starlette`, `pydantic`, `uvicorn` | Automatic OpenAPI 3.1 schema generation, async endpoints, dependency injection, ASGI testing, SSE streaming | Single-process unless paired with workers (ideal for local benchmark + control plane server) | **ADOPT** (Both the Logistics Benchmark API and the Control Plane REST/SSE backend) |
| **microsoft/playwright** | **Apache 2.0** — Permissive, commercial-friendly | Very High (Microsoft) | **v1.66+** | Low (TypeScript `@playwright/test` `APIRequestContext`) | Node.js 18+ | Zero-AI deterministic API regression execution, reusable `APIRequestContext`, built-in assertions, HTML/JSON/JUnit reporters, CI/CD native | Node.js ecosystem (intentionally separated into `regression-suite/` TypeScript package) | **ADOPT** (Target framework for Regression Generation Agent) |
| **e2e-inc/scout** (`@testerarmy/scout`) | **MIT** — Permissive, commercial-friendly | Early-stage (`v0.3.0`, Sep 2026) | **v0.3.0** | Medium (Node CLI intended as a tool driven by external coding agents) | Node.js | Clean safety idioms: host locking, default-deny mutation gate, automatic secret redaction, baseline sweeps, spec-less fallback checks, CI coverage gates | Early-stage (`0.3.0`); Node CLI wrapper only; lacks Python ADK multi-agent orchestration, k6 performance testing, oasdiff migration parity, independent benchmark evaluator, and enterprise dashboard | **SELECTIVELY REUSE patterns / DO NOT ADOPT runtime dependency** (implement host locking, mutation gates, secret redaction, and sweep coverage natively in our unified Python Policy Engine) |

---

## 2. Key Architectural Decisions (ADRs)

### ADR-001: Hybrid Polyglot Stack (Python Core + TypeScript Dashboard & Playwright Regression + Go CLIs)
- **Context:** `google/adk-python`, `schemathesis`, `fastapi`, and `opentelemetry-sdk` are Python-native; `playwright` and Next.js/React/Tailwind/shadcn UI are TypeScript-native; `k6` and `oasdiff` are standalone Go binaries.
- **Decision:** Keep the smallest clean split:
  - `backend/` (Python 3.13 + `uv`): Core Agent Engine, Safety Policy, Deterministic Validators, Schemathesis Runner, Google ADK Orchestrator, Multi-Provider Abstraction, Performance Runner (`k6`), Migration Engine (`oasdiff` + runtime parity), Report Exporters, Control Plane FastAPI + SSE server, SQLite storage.
  - `benchmark_api/` (Python FastAPI, strictly isolated): Logistics & Package Delivery API supporting `seeded`, `clean`, `legacy-v1`, and `v2-migration` profiles, instrumented with OpenTelemetry spans.
  - `evaluator/` (Python, strictly isolated): Ground-truth defect registry and independent benchmark scoring engine (precision, recall, F1, false positives, cost-per-confirmed-defect, multi-run consistency).
  - `regression_suite/` (TypeScript + `@playwright/test`): Standalone generated Playwright API regression suite with zero AI runtime dependency.
  - `dashboard/` (TypeScript + Next.js + Tailwind CSS + Recharts/Lucide): Enterprise quality & performance engineering UI backed exclusively by live SQLite & SSE execution data.
- **Consequence:** Every component uses its native first-class ecosystem without awkward cross-language bindings.

### ADR-002: Deterministic Verdicts & Architecture Isolation (Inherited from Existing Exploratory QA Agent)
- **Context:** Inspection of the existing `ai-exploratory-qa-agent` (read-only) highlighted five high-rigor principles that eliminate AI hallucination and benchmark contamination:
  1. Verdicts are deterministic (AI selects hypotheses and workflows; code oracles, Schemathesis, and invariants issue pass/fail).
  2. Findings require reproduction + evidence strength (`strong` / `moderate` / `weak`) before classification as `confirmed` vs `suspected`.
  3. Safety containment is enforced in code (host allowlist, read-only mode, mutation approval gate, budget reservation ledger), never solely in prompts.
  4. Ground truth is strictly isolated from agent, server, reporting, and dashboard code — verified automatically by an architecture test (`tests/test_architecture.py`).
  5. Benchmark metrics (recall, precision, F1) are computed only by the independent evaluator, never mixed with live operational metrics.
- **Decision:** Adopt all five engineering principles as hard invariants in this project.

### ADR-003: Multi-Provider Abstraction with Pre-Execution Cost Reservation
- **Context:** The system must support Google Gemini (initial live provider via ADK / `google-genai`), Anthropic Claude, OpenAI, Ollama local models, and a zero-cost Deterministic baseline without altering core testing logic or incurring unapproved API charges.
- **Decision:** Define a unified `AIProvider` protocol (`plan`, `next_action`, `investigate`) backed by a SQLite-persisted `BudgetLedger` that reserves worst-case token cost before every live LLM call and settles actual token usage afterward. Default provider is `deterministic` (`$0.00`). Live providers activate strictly when explicitly selected and configured with valid API credentials.

### ADR-004: Logistics & Package Delivery Benchmark Domain
- **Context:** Per project amendments, replace the generic e-commerce mock with an enterprise **Logistics & Package Delivery REST API** exposing 12 domain areas (Auth, Shipments, Tracking, Delivery Status, Driver Assignment, Routes, Geofencing, Timestamps, Address Validation, Billing, Proof of Delivery, Customer Notifications, International Shipments) with 15 realistic seeded enterprise defects plus a `clean` variant (false-positive testing) and a `legacy-v1` vs `v2` migration pair.
- **Decision:** Build `benchmark_api` using FastAPI + OpenTelemetry tracing, where defect switches live exclusively in `benchmark_api/fault_config.py` and ground truth lives exclusively in `evaluator/ground_truth.py`. Neither module may ever be imported by `agent/` or `server/`.

### ADR-005: OpenTelemetry Correlation Without Requiring Docker
- **Context:** The local Windows environment does not have Docker installed, preventing deployment of `open-telemetry/opentelemetry-demo`.
- **Decision:** Instrument both the HTTP Execution Agent (injecting W3C `traceparent` headers) and the FastAPI Logistics Benchmark API (via `opentelemetry-sdk` + `FastAPIInstrumentor` + custom span processor storing trace trees to an internal telemetry ring buffer exposed only via a realistic `/_telemetry/traces/{trace_id}` observability endpoint simulating Jaeger/Tempo). This enables genuine trace-correlated detection of "200 OK with missing downstream persistence/notification spans" locally with zero Docker dependency, while also shipping a `docker-compose.yml` for containerized deployment.

### ADR-006: Local Environment & Tooling Adaptations
- **Observed Environment:** Windows 11, Python 3.13.17, `uv 0.13.12`, Node.js `v26.15.0`, `npm.cmd 11.21.3` (PowerShell script execution policy blocks `npm.ps1`, so `npm.cmd`/`npx.cmd` are used cleanly), Git `2.56.0`, no Docker/Ollama/k6/oasdiff pre-installed, no paid API keys in environment.
- **Decision:** Use `uv` for fast reproducible Python virtual environments; install portable Windows release binaries of `k6` and `oasdiff` into `.tools/` (gitignored) if downloadable cleanly, while ensuring full native fallback implementations so tests succeed on any machine.
