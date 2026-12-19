# Connecting to Mainstream AI Assistants (MCP & Agent Skill)

This repository ships both a standards-compliant **Model Context Protocol (MCP) Server** (`api-qa-mcp` supporting `stdio` and `streamable-http`) and a cross-agent **`SKILL.md`**, so any mainstream AI assistant can autonomously run API exploration, Grafana `k6` load tests, `oasdiff` migration parity checks, Playwright regression generation, and return a **fresh per-run dashboard URL** (`http://localhost:3050/?run_id=<run_id>`).

---

## Exposed MCP Tools

| Tool | What It Does |
|---|---|
| `explore_api` | Runs autonomous API exploration with optional plain-English `custom_instructions`. Creates a unique `run_id` and returns a fresh run-scoped dashboard URL (`http://localhost:3050/?run_id=<run_id>`, or `&isolated=1` for a strict clean-slate view). |
| `run_performance_test` | Runs Grafana `k6` (`baseline`, `load`, `stress`, `spike`, `endurance`) and attaches results to `run_id`. |
| `compare_api_migration` | Runs `oasdiff` OpenAPI breaking-change detection + runtime response parity comparison across two environments. |
| `generate_playwright_regression` | Generates standalone zero-AI Playwright TypeScript API regression tests for `run_id`. |
| `export_defect_report` | Exports sanitized `html`, `pdf`, `json`, `csv`, `markdown`, or `jira` reports. |
| `get_dashboard_url` | Ensures the Control Plane (`8100`) & Dashboard (`3050`) are running and returns the run-scoped dashboard link. |

---

## Platform Setup Guides

Replace `/ABS/PATH/TO/ai-api-quality-agent` with your cloned repo path (on Windows use `/.venv/Scripts/python.exe`; on macOS/Linux use `/.venv/bin/python`).

### 1. Google Antigravity
Add to your Antigravity MCP config (`mcp_config.json`) or install `SKILL.md` in your skills directory:
```json
{
  "mcpServers": {
    "ai-api-quality-agent": {
      "command": "/ABS/PATH/TO/ai-api-quality-agent/.venv/bin/python",
      "args": ["-m", "api_qa_agent.mcp_server"],
      "cwd": "/ABS/PATH/TO/ai-api-quality-agent"
    }
  }
}
```

### 2. Google Gemini CLI (`~/.gemini/settings.json`)
```json
{
  "mcpServers": {
    "ai-api-quality-agent": {
      "command": "/ABS/PATH/TO/ai-api-quality-agent/.venv/bin/python",
      "args": ["-m", "api_qa_agent.mcp_server"],
      "cwd": "/ABS/PATH/TO/ai-api-quality-agent"
    }
  }
}
```

### 3. Anthropic Claude Code & Claude Desktop
- **Claude Code:** Automatically detects `.mcp.json` at the repo root, or register globally:
  ```bash
  claude mcp add ai-api-quality-agent -- /ABS/PATH/TO/ai-api-quality-agent/.venv/bin/python -m api_qa_agent.mcp_server
  ```
- **Claude Desktop (`claude_desktop_config.json`):** Use the same `mcpServers` JSON block shown above.

### 4. OpenAI ChatGPT & OpenAI Codex CLI
- **OpenAI Codex CLI (`~/.codex/config.toml`):**
  ```toml
  [mcp_servers.ai_api_quality_agent]
  command = "/ABS/PATH/TO/ai-api-quality-agent/.venv/bin/python"
  args = ["-m", "api_qa_agent.mcp_server"]
  cwd = "/ABS/PATH/TO/ai-api-quality-agent"
  ```
- **ChatGPT (Custom MCP Connector via Streamable HTTP):**
  Start the MCP server in HTTP mode:
  ```bash
  .venv/bin/python -m api_qa_agent.mcp_server --transport streamable-http --host 127.0.0.1 --port 8150
  ```
  Then connect ChatGPT's Developer / MCP Connector to `http://127.0.0.1:8150/mcp` (or expose over an authorized tunnel if connecting from cloud ChatGPT).

### 5. GitHub Copilot (VS Code `.vscode/mcp.json`)
```json
{
  "servers": {
    "ai-api-quality-agent": {
      "type": "stdio",
      "command": "${workspaceFolder}/.venv/bin/python",
      "args": ["-m", "api_qa_agent.mcp_server"]
    }
  }
}
```

### 6. Cursor (`.cursor/mcp.json`) & Windsurf
Cursor and Windsurf read the exact same `mcpServers` JSON format as Antigravity/Claude:
```json
{
  "mcpServers": {
    "ai-api-quality-agent": {
      "command": "/ABS/PATH/TO/ai-api-quality-agent/.venv/bin/python",
      "args": ["-m", "api_qa_agent.mcp_server"],
      "cwd": "/ABS/PATH/TO/ai-api-quality-agent"
    }
  }
}
```

---

## Example Prompts Users Can Type in Any AI Chat

- *"Test `http://localhost:8200`, focus on billing and international customs, skip notifications, and give me the fresh dashboard link."*
- *"Run a 6-VU Grafana k6 load test on `http://localhost:8200/api/v1/routes` and tell me if P95 breaches 150ms."*
- *"Compare `http://localhost:8212` (legacy) against `http://localhost:8213` (v2) using oasdiff and runtime parity."*
- *"Generate a zero-AI Playwright regression suite from my last run and export an Executive PDF report."*
