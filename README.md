# AI API Quality & Performance Engineering Agent

An autonomous, production-grade AI API Quality, Security, Migration, and Performance Engineering Agent built on a deterministic-verdict architecture.

> **Status:** Active implementation — see [PROJECT_PLAN.md](PROJECT_PLAN.md), [DECISIONS.md](DECISIONS.md), and [PROGRESS.md](PROGRESS.md) for architecture details and live phase tracking.

## Core Capabilities

- **Multi-Agent Architecture:** Google ADK orchestration with pluggable providers (`deterministic`, Google Gemini, Anthropic Claude, OpenAI, local Ollama) and pre-flight cost reservation ledger.
- **Deterministic Validation & Contract Testing:** Schemathesis property-based/schema testing paired with deterministic business-rule, persistence, state-transition, timezone, and cross-endpoint consistency oracles.
- **Performance Engineering:** Grafana `k6` integration supporting baseline, load, stress, spike, and endurance profiles with P50/P95/P99 latency, throughput, error-rate thresholds, and regression detection.
- **API Migration & Parity Testing:** `oasdiff` OpenAPI breaking-change detection paired with deterministic dual-environment runtime parity comparison and dynamic-field exclusions.
- **OpenTelemetry Observability Correlation:** W3C `traceparent` header propagation and trace-span verification to surface silent downstream failures behind `200 OK` responses.
- **Zero-AI Playwright Regression Suite Generation:** Converts verified workflows and confirmed defects into standalone, typed Playwright TypeScript API tests.
- **Enterprise Dashboard & Reporting:** Next.js + Tailwind dashboard backed by live SQLite execution data, SSE streaming, and 6-format defect exports (HTML, PDF, JSON, CSV, Markdown, Jira).
- **Isolated Logistics Benchmark & Independent Evaluator:** FastAPI Logistics & Package Delivery API with 15 realistic seeded defects, a clean false-positive control mode, and a legacy/v2 migration pair evaluated strictly without ground-truth leakage.
