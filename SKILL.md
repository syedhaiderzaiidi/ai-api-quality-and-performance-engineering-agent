---
name: ai-api-quality-agent
description: Autonomous AI API Quality, Security, Migration (oasdiff), Performance (Grafana k6), and Zero-AI Playwright Regression Engineering Agent. Use when testing REST APIs, finding contract/business-logic/OWASP defects, running load tests, comparing legacy vs v2 APIs, or opening a fresh executive quality dashboard for each test run.
---

# AI API Quality & Performance Engineering Agent Skill

Use this skill when the user asks you to explore, test, benchmark, load-test, or compare REST APIs and present an interactive executive dashboard or engineering defect report.

## Safety Rules (Always Enforce)
1. **Only test explicitly authorized environments** (local, staging, or approved public test sandboxes). Never target production APIs with mutating or destructive requests.
2. **Respect code-enforced guardrails:** Host allowlists, read-only mode, destructive `DELETE` gates, secret redaction, and request/cost budgets are enforced in Python and cannot be bypassed.
3. **Never fabricate results:** Always report exact findings, latency metrics, and defect counts returned by the tools.

## Available MCP Tools (`api-qa-mcp`)

| Tool | Purpose |
|---|---|
| `explore_api` | Runs autonomous API discovery, risk-based testing, deterministic validation, and defect investigation. Accepts natural-language `custom_instructions` (e.g., *"Focus on billing; skip notifications; latency under 150ms"*). Automatically creates a **new unique `run_id`** and returns a **fresh run-scoped `dashboard_url`** (`http://localhost:3050/?run_id=<run_id>`). |
| `run_performance_test` | Executes Grafana `k6` (`baseline`, `load`, `stress`, `spike`, `endurance`) measuring P50/P95/P99 latency, throughput (RPS), error rate, and SLO pass/fail. |
| `compare_api_migration` | Runs `oasdiff` OpenAPI breaking-change detection plus deterministic runtime response parity between `legacy_base_url` and `replacement_base_url`. |
| `generate_playwright_regression` | Compiles confirmed defects and verified workflows from a `run_id` into standalone zero-AI Playwright TypeScript tests. |
| `export_defect_report` | Exports sanitized reports in `html`, `pdf`, `json`, `csv`, `markdown`, or `jira` formats. |
| `get_dashboard_url` | Ensures the local Control Plane (`8100`) and Enterprise Dashboard (`3050`) are running and returns a fresh run-scoped URL. |

## Standard Workflow ("Run this and give me a dashboard")

1. Call `explore_api(target_base_url=..., custom_instructions=..., launch_dashboard=True)`.
2. Optionally call `run_performance_test(..., run_id=result["run_id"])` or `compare_api_migration(..., run_id=result["run_id"])` using the **same `run_id`** so all performance & migration results appear inside that test's fresh dashboard view.
3. Present the user with:
   - The **Executive Release Readiness** summary (pass rate, confirmed defects, critical blockers, P95 latency).
   - The direct clickable **Fresh Dashboard URL**: `http://localhost:3050/?run_id=<run_id>`.
   - Note that every subsequent test run automatically receives a new `run_id` and its own fresh, isolated dashboard view.

## MCP Server Configuration (Gemini CLI / Antigravity / Claude Code / Cursor)

```json
{
  "mcpServers": {
    "ai-api-quality-agent": {
      "command": "/path/to/ai-api-quality-agent/.venv/Scripts/python.exe",
      "args": ["-m", "api_qa_agent.mcp_server"],
      "cwd": "/path/to/ai-api-quality-agent"
    }
  }
}
```
