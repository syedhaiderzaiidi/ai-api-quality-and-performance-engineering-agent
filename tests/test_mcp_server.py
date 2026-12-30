"""Unit & integration tests for the universal MCP Server (Antigravity, Gemini, Claude, ChatGPT, Copilot, Cursor)."""

from __future__ import annotations

import socket
import threading
import time
from pathlib import Path

import pytest
import uvicorn

import api_qa_agent.mcp_server as mcp_mod
from benchmark_api.app import create_app


@pytest.mark.asyncio
async def test_mcp_server_registers_all_six_tools() -> None:
    tools = await mcp_mod.mcp.list_tools()
    names = {t.name for t in tools}
    expected = {
        "explore_api",
        "run_performance_test",
        "compare_api_migration",
        "generate_playwright_regression",
        "export_defect_report",
        "get_dashboard_url",
    }
    assert expected.issubset(names)


@pytest.mark.asyncio
async def test_every_mcp_tool_declares_all_safety_hints() -> None:
    for tool in await mcp_mod.mcp.list_tools():
        assert tool.annotations is not None, tool.name
        hints = tool.annotations.model_dump(by_alias=True)
        for hint in ("readOnlyHint", "destructiveHint", "idempotentHint", "openWorldHint"):
            assert isinstance(hints[hint], bool), f"{tool.name} is missing {hint}"


@pytest.mark.asyncio
async def test_mcp_explore_returns_fresh_run_scoped_dashboard_url(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db_file = tmp_path / "mcp_test.db"
    monkeypatch.setattr(mcp_mod, "DEFAULT_DB", str(db_file))

    app = create_app("clean")
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=8235, log_level="error"))
    t = threading.Thread(target=srv.run, daemon=True)
    t.start()
    for _ in range(40):
        try:
            with socket.create_connection(("127.0.0.1", 8235), timeout=0.2):
                break
        except OSError:
            time.sleep(0.05)

    try:
        creds = {"dispatcher": {"email": "dispatcher@swiftroute.test", "password": "dispatch123"}}
        r1 = await mcp_mod.explore_api(
            target_base_url="http://127.0.0.1:8235",
            mode="smoke",
            provider="deterministic",
            custom_instructions="Read-only smoke check",
            credentials=creds,
            launch_dashboard=False,
        )
        r2 = await mcp_mod.explore_api(
            target_base_url="http://127.0.0.1:8235",
            mode="smoke",
            provider="deterministic",
            credentials=creds,
            launch_dashboard=False,
            isolated_dashboard=True,
        )

        assert r1["status"] == "completed"
        assert r2["status"] == "completed"
        # Every run creates a unique fresh run_id and dashboard URL!
        assert r1["run_id"] != r2["run_id"]
        assert f"?run_id={r1['run_id']}" in r1["dashboard_url"]
        assert f"?run_id={r2['run_id']}&isolated=1" in r2["dashboard_url"]
        assert r1["summary"]["confirmed_defects"] == 0

        # Export report via MCP tool
        exp = mcp_mod.export_defect_report(r1["run_id"], fmt="markdown", output_path=str(tmp_path / "out.md"))
        assert Path(exp["output_path"]).exists()

        # Dashboard URL helper
        dash = mcp_mod.get_dashboard_url(r2["run_id"], ensure_running=False, isolated=True)
        assert dash["dashboard_url"].endswith(f"?run_id={r2['run_id']}&isolated=1")
    finally:
        srv.should_exit = True
        t.join(timeout=3.0)
