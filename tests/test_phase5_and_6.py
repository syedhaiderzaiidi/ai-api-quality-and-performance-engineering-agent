"""Phase 5 & 6 tests: Regression generation, 6-format sanitized exports, and Control Plane API."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from api_qa_agent.agents.orchestrator import AutonomousAPIOrchestrator
from api_qa_agent.agents.regression_gen import RegressionGenerationAgent
from api_qa_agent.core.models import ProviderKind, RunConfig, TestingMode
from api_qa_agent.core.storage import RunStore
from api_qa_agent.reporting.exporter import ReportExporter
from api_qa_agent.server.app import create_server
from benchmark_api.app import create_app


@pytest.mark.asyncio
async def test_six_format_exports_and_control_plane_api(tmp_path: Path) -> None:
    db_file = tmp_path / "test_cp.db"
    reg_dir = tmp_path / "reg_out"

    # Run a real seeded exploration into temp DB
    seeded_app = create_app("seeded")
    seeded_client = httpx.AsyncClient(transport=httpx.ASGITransport(app=seeded_app), base_url="http://127.0.0.1:8200")
    store = RunStore(db_file)
    try:
        orch = AutonomousAPIOrchestrator(store=store, http_client=seeded_client)
        cfg = RunConfig(
            target_base_url="http://127.0.0.1:8200",
            mode=TestingMode.EXPLORATORY,
            provider=ProviderKind.DETERMINISTIC,
            allowed_hosts=["127.0.0.1"],
            max_requests=220,
            rate_limit_rps=250.0,
            credentials={
                "dispatcher": {"email": "dispatcher@swiftroute.test", "password": "dispatch123"},
                "customer_a": {"email": "customer_a@acme.test", "password": "acme123"},
            },
            run_schemathesis=False,
        )
        summary, findings, _ = await orch.run(cfg)
        assert summary.confirmed_defects >= 15
    finally:
        await seeded_client.aclose()
        store.close()

    # Exercise Control Plane FastAPI server against the temp DB
    cp_app = create_server(db_path=str(db_file), regression_dir=str(reg_dir))
    cp_client = httpx.AsyncClient(transport=httpx.ASGITransport(app=cp_app), base_url="http://127.0.0.1:8100")
    try:
        ov = (await cp_client.get("/api/overview")).json()
        assert ov["confirmed_defects"] >= 15
        assert ov["total_runs"] == 1

        # Generate Playwright regression suite via API
        gen_res = (await cp_client.post(f"/api/regression/generate/{summary.run_id}")).json()
        assert gen_res["requires_ai"] is False
        assert gen_res["total_tests_generated"] >= 15
        assert (reg_dir / "playwright.config.ts").exists()
        assert (reg_dir / "src" / "clients" / "apiClient.ts").exists()
        assert (reg_dir / "src" / "helpers" / "authHelper.ts").exists()

        # Verify all 6 report export formats and ensure NO leaked credentials
        for fmt in ("html", "pdf", "json", "csv", "markdown", "jira"):
            resp = await cp_client.get(f"/api/reports/{summary.run_id}/{fmt}")
            assert resp.status_code == 200, f"Export format {fmt} failed"
            if fmt == "pdf":
                assert resp.content.startswith(b"%PDF")
            else:
                text = resp.text
                assert len(text) > 100
                assert "dispatch123" not in text
                assert "acme123" not in text
                assert "sr_USR-" not in text
                if fmt == "jira":
                    jdata = json.loads(text)
                    assert len(jdata["issueUpdates"]) >= 15

        # Verify defect retest status update
        defects_list = (await cp_client.get("/api/defects")).json()
        first_id = defects_list[0]["defect_id"]
        patched = (await cp_client.patch(f"/api/defects/{first_id}/retest", json={"retest_status": "verified"})).json()
        assert patched["retest_status"] == "verified"

        # Verify regression ZIP download
        zresp = await cp_client.get("/api/regression/download")
        assert zresp.status_code == 200
        assert zresp.content[:2] == b"PK"

        # Verify audit log
        audit = (await cp_client.get("/api/audit")).json()
        assert len(audit) > 0
    finally:
        await cp_client.aclose()
