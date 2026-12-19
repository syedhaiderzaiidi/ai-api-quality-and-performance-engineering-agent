"""Executes the generated zero-AI Playwright TypeScript regression suite against live Clean & Seeded servers."""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import uvicorn

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from api_qa_agent.core.storage import RunStore
from benchmark_api.app import create_app


def _start_server(mode: str, port: int) -> tuple[uvicorn.Server, threading.Thread]:
    app = create_app(mode)
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
    t = threading.Thread(target=srv.run, daemon=True)
    t.start()
    for _ in range(50):
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.2):
                break
        except OSError:
            time.sleep(0.1)
    return srv, t


def main() -> None:
    reg_dir = ROOT / "regression_suite"
    env_base = os.environ.copy()
    env_base.update({
        "API_OPERATOR_EMAIL": "dispatcher@swiftroute.test",
        "API_OPERATOR_PASSWORD": "dispatch123",
        "API_CUSTOMER_EMAIL": "customer_a@acme.test",
        "API_CUSTOMER_PASSWORD": "acme123",
    })

    # 1. Verify against Seeded buggy API (defect guards MUST fail!)
    srv_s, t_s = _start_server("seeded", 8221)
    try:
        env_s = {**env_base, "API_BASE_URL": "http://127.0.0.1:8221"}
        proc_s = subprocess.run(
            ["npx.cmd", "playwright", "test", "tests/generated/confirmed-defects.spec.ts", "--reporter=json"],
            cwd=str(reg_dir),
            env=env_s,
            capture_output=True,
            text=True,
            timeout=90,
        )
        seeded_json = json.loads(proc_s.stdout) if proc_s.stdout.strip().startswith("{") else {}
        seeded_stats = seeded_json.get("stats", {})
    finally:
        srv_s.should_exit = True
        t_s.join(timeout=3.0)

    # 2. Verify full regression suite against Clean fixed API (MUST pass 100% with ZERO AI!)
    srv_c, t_c = _start_server("clean", 8220)
    try:
        env_c = {**env_base, "API_BASE_URL": "http://127.0.0.1:8220"}
        proc_c = subprocess.run(
            ["npx.cmd", "playwright", "test"],
            cwd=str(reg_dir),
            env=env_c,
            capture_output=True,
            text=True,
            timeout=90,
        )
        print(proc_c.stdout)
        if proc_c.returncode != 0:
            print(proc_c.stderr)
        res_file = reg_dir / "test-results" / "regression-results.json"
        clean_json = json.loads(res_file.read_text(encoding="utf-8")) if res_file.exists() else {}
        clean_stats = clean_json.get("stats", {})
    finally:
        srv_c.should_exit = True
        t_c.join(timeout=3.0)

    expected_ok = int(clean_stats.get("expected", 0))
    unexpected_fail = int(clean_stats.get("unexpected", 0))
    total_clean = expected_ok + unexpected_fail
    pass_rate = round((expected_ok / total_clean * 100.0) if total_clean else 0.0, 1)

    # Update SQLite evaluation record with verified regression pass rate
    store = RunStore(ROOT / "data" / "api_quality_agent.db")
    evals = store.get_evaluations()
    for ev in evals:
        if ev.target_profile == "seeded":
            ev.regression_gen_success = True
            ev.regression_pass_rate = pass_rate
            store.save_evaluation(ev)
    store.close()

    print(json.dumps({
        "clean_api_regression": {"passed": expected_ok, "failed": unexpected_fail, "pass_rate_pct": pass_rate},
        "seeded_api_defect_guards": {
            "caught_failures": int(seeded_stats.get("unexpected", 0)),
            "passed": int(seeded_stats.get("expected", 0)),
        },
    }, indent=2))
    if unexpected_fail > 0 or total_clean == 0:
        sys.exit(1)


if __name__ == "__main__":
    main()
