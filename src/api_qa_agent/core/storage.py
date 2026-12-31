"""SQLite persistence layer for runs, endpoints, executions, defects, performance, migration, and audit logs."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from threading import Lock
from typing import Any

from api_qa_agent.core.models import (
    DefectFinding,
    EndpointSpec,
    EvaluationScorecard,
    HttpExecutionRecord,
    MigrationComparisonResult,
    PerformanceRunResult,
    RunSummary,
    utc_now_iso,
)

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY,
    status TEXT NOT NULL,
    mode TEXT NOT NULL,
    provider TEXT NOT NULL,
    model_name TEXT DEFAULT '',
    target_base_url TEXT NOT NULL,
    environment TEXT DEFAULT 'local',
    started_at TEXT NOT NULL,
    finished_at TEXT,
    duration_seconds REAL DEFAULT 0,
    endpoints_discovered INTEGER DEFAULT 0,
    endpoints_tested INTEGER DEFAULT 0,
    coverage_pct REAL DEFAULT 0,
    total_requests INTEGER DEFAULT 0,
    duplicate_requests INTEGER DEFAULT 0,
    passed_checks INTEGER DEFAULT 0,
    failed_checks INTEGER DEFAULT 0,
    pass_rate REAL DEFAULT 0,
    confirmed_defects INTEGER DEFAULT 0,
    suspected_defects INTEGER DEFAULT 0,
    tokens_used INTEGER DEFAULT 0,
    estimated_cost_usd REAL DEFAULT 0,
    regression_tests_generated INTEGER DEFAULT 0,
    error_message TEXT,
    config_json TEXT DEFAULT '{}',
    skipped_checks_json TEXT DEFAULT '[]'
);

CREATE TABLE IF NOT EXISTS endpoints (
    id TEXT NOT NULL,
    run_id TEXT NOT NULL,
    method TEXT NOT NULL,
    path TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    PRIMARY KEY (run_id, id)
);

CREATE TABLE IF NOT EXISTS executions (
    id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    scenario_id TEXT NOT NULL,
    method TEXT NOT NULL,
    path TEXT NOT NULL,
    status_code INTEGER DEFAULT 0,
    latency_ms REAL DEFAULT 0,
    passed INTEGER DEFAULT 1,
    timestamp_utc TEXT NOT NULL,
    payload_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS defects (
    defect_id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    fingerprint TEXT NOT NULL,
    severity TEXT NOT NULL,
    confidence TEXT NOT NULL,
    classification TEXT NOT NULL,
    endpoint TEXT NOT NULL,
    method TEXT NOT NULL,
    retest_status TEXT DEFAULT 'open',
    created_at TEXT NOT NULL,
    payload_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS performance_runs (
    id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    profile TEXT NOT NULL,
    engine TEXT NOT NULL,
    endpoint TEXT NOT NULL,
    p95_ms REAL NOT NULL,
    thresholds_passed INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    payload_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS migration_comparisons (
    id TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    parity_pass_rate REAL NOT NULL,
    created_at TEXT NOT NULL,
    payload_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS evaluations (
    eval_id TEXT PRIMARY KEY,
    provider TEXT NOT NULL,
    target_profile TEXT NOT NULL,
    detection_rate REAL NOT NULL,
    precision_score REAL NOT NULL,
    recall_score REAL NOT NULL,
    f1_score REAL NOT NULL,
    created_at TEXT NOT NULL,
    payload_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS audit_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id TEXT,
    timestamp_utc TEXT NOT NULL,
    action TEXT NOT NULL,
    outcome TEXT NOT NULL,
    details_json TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_executions_run ON executions(run_id);
CREATE INDEX IF NOT EXISTS idx_defects_run ON defects(run_id);
CREATE INDEX IF NOT EXISTS idx_perf_run ON performance_runs(run_id);
CREATE INDEX IF NOT EXISTS idx_mig_run ON migration_comparisons(run_id);
CREATE INDEX IF NOT EXISTS idx_audit_run ON audit_logs(run_id);
"""


class RunStore:
    """Thread-safe SQLite store for execution history, defects, benchmarks, and audit trails."""

    def __init__(self, db_path: str | Path = "data/api_quality_agent.db") -> None:
        self.db_path = Path(db_path)
        if str(db_path) != ":memory:":
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = Lock()
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.executescript(SCHEMA_SQL)
            # Databases created before this column existed.
            if "skipped_checks_json" not in {r["name"] for r in self._conn.execute("PRAGMA table_info(runs)")}:
                self._conn.execute("ALTER TABLE runs ADD COLUMN skipped_checks_json TEXT DEFAULT '[]'")
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def save_run(self, summary: RunSummary, config_dict: dict[str, Any] | None = None) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO runs (
                    run_id, status, mode, provider, model_name, target_base_url, environment,
                    started_at, finished_at, duration_seconds, endpoints_discovered, endpoints_tested,
                    coverage_pct, total_requests, duplicate_requests, passed_checks, failed_checks,
                    pass_rate, confirmed_defects, suspected_defects, tokens_used, estimated_cost_usd,
                    regression_tests_generated, error_message, config_json,
                    skipped_checks_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(run_id) DO UPDATE SET
                    status=excluded.status,
                    finished_at=excluded.finished_at,
                    duration_seconds=excluded.duration_seconds,
                    endpoints_discovered=excluded.endpoints_discovered,
                    endpoints_tested=excluded.endpoints_tested,
                    coverage_pct=excluded.coverage_pct,
                    total_requests=excluded.total_requests,
                    duplicate_requests=excluded.duplicate_requests,
                    passed_checks=excluded.passed_checks,
                    failed_checks=excluded.failed_checks,
                    pass_rate=excluded.pass_rate,
                    confirmed_defects=excluded.confirmed_defects,
                    suspected_defects=excluded.suspected_defects,
                    tokens_used=excluded.tokens_used,
                    estimated_cost_usd=excluded.estimated_cost_usd,
                    regression_tests_generated=excluded.regression_tests_generated,
                    error_message=excluded.error_message,
                    skipped_checks_json=excluded.skipped_checks_json
                """,
                (
                    summary.run_id,
                    summary.status.value,
                    summary.mode.value,
                    summary.provider.value,
                    summary.model_name,
                    summary.target_base_url,
                    summary.environment,
                    summary.started_at,
                    summary.finished_at,
                    summary.duration_seconds,
                    summary.endpoints_discovered,
                    summary.endpoints_tested,
                    summary.coverage_pct,
                    summary.total_requests,
                    summary.duplicate_requests,
                    summary.passed_checks,
                    summary.failed_checks,
                    summary.pass_rate,
                    summary.confirmed_defects,
                    summary.suspected_defects,
                    summary.tokens_used,
                    summary.estimated_cost_usd,
                    summary.regression_tests_generated,
                    summary.error_message,
                    json.dumps(config_dict or {}),
                    json.dumps([s.model_dump() for s in summary.skipped_checks]),
                ),
            )
            self._conn.commit()

    @staticmethod
    def _run_from_row(row: sqlite3.Row) -> RunSummary:
        d = dict(row)
        d.pop("config_json", None)
        d["skipped_checks"] = json.loads(d.pop("skipped_checks_json", None) or "[]")
        return RunSummary(**d)

    def get_run(self, run_id: str) -> RunSummary | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM runs WHERE run_id = ?", (run_id,)).fetchone()
        if not row:
            return None
        return self._run_from_row(row)

    def list_runs(self, limit: int = 50) -> list[RunSummary]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM runs ORDER BY started_at DESC LIMIT ?", (limit,)
            ).fetchall()
        return [self._run_from_row(r) for r in rows]

    def save_endpoints(self, run_id: str, endpoints: list[EndpointSpec]) -> None:
        with self._lock:
            self._conn.executemany(
                """
                INSERT OR REPLACE INTO endpoints (id, run_id, method, path, payload_json)
                VALUES (?, ?, ?, ?, ?)
                """,
                [(ep.id, run_id, ep.method, ep.path, ep.model_dump_json()) for ep in endpoints],
            )
            self._conn.commit()

    def get_endpoints(self, run_id: str) -> list[EndpointSpec]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT payload_json FROM endpoints WHERE run_id = ? ORDER BY path, method", (run_id,)
            ).fetchall()
        return [EndpointSpec.model_validate_json(r["payload_json"]) for r in rows]

    def save_execution(self, rec: HttpExecutionRecord) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO executions (
                    id, run_id, scenario_id, method, path, status_code, latency_ms, passed, timestamp_utc, payload_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    rec.id,
                    rec.run_id,
                    rec.scenario_id,
                    rec.method,
                    rec.path,
                    rec.status_code,
                    rec.latency_ms,
                    1 if rec.passed else 0,
                    rec.timestamp_utc,
                    rec.model_dump_json(),
                ),
            )
            self._conn.commit()

    def get_executions(self, run_id: str, limit: int = 500) -> list[HttpExecutionRecord]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT payload_json FROM executions WHERE run_id = ? ORDER BY timestamp_utc ASC LIMIT ?",
                (run_id, limit),
            ).fetchall()
        return [HttpExecutionRecord.model_validate_json(r["payload_json"]) for r in rows]

    def save_defect(self, finding: DefectFinding) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO defects (
                    defect_id, run_id, fingerprint, severity, confidence, classification,
                    endpoint, method, retest_status, created_at, payload_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    finding.defect_id,
                    finding.run_id,
                    finding.fingerprint,
                    finding.severity.value,
                    finding.confidence.value,
                    finding.classification.value,
                    finding.endpoint,
                    finding.method,
                    finding.retest_status,
                    finding.created_at,
                    finding.model_dump_json(),
                ),
            )
            self._conn.commit()

    def get_defects(self, run_id: str | None = None) -> list[DefectFinding]:
        with self._lock:
            if run_id:
                rows = self._conn.execute(
                    "SELECT payload_json FROM defects WHERE run_id = ? ORDER BY created_at DESC",
                    (run_id,),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT payload_json FROM defects ORDER BY created_at DESC LIMIT 500"
                ).fetchall()
        return [DefectFinding.model_validate_json(r["payload_json"]) for r in rows]

    def update_defect_retest(self, defect_id: str, retest_status: str) -> DefectFinding | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT payload_json FROM defects WHERE defect_id = ?", (defect_id,)
            ).fetchone()
            if not row:
                return None
            finding = DefectFinding.model_validate_json(row["payload_json"])
            finding.retest_status = retest_status
            self._conn.execute(
                "UPDATE defects SET retest_status = ?, payload_json = ? WHERE defect_id = ?",
                (retest_status, finding.model_dump_json(), defect_id),
            )
            self._conn.commit()
            return finding

    def save_performance_run(self, perf: PerformanceRunResult) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO performance_runs (
                    id, run_id, profile, engine, endpoint, p95_ms, thresholds_passed, created_at, payload_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    perf.id,
                    perf.run_id,
                    perf.profile,
                    perf.engine,
                    perf.endpoint,
                    perf.p95_ms,
                    1 if perf.thresholds_passed else 0,
                    perf.created_at,
                    perf.model_dump_json(),
                ),
            )
            self._conn.commit()

    def get_performance_runs(self, run_id: str | None = None) -> list[PerformanceRunResult]:
        with self._lock:
            if run_id:
                rows = self._conn.execute(
                    "SELECT payload_json FROM performance_runs WHERE run_id = ? ORDER BY created_at DESC",
                    (run_id,),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT payload_json FROM performance_runs ORDER BY created_at DESC LIMIT 100"
                ).fetchall()
        return [PerformanceRunResult.model_validate_json(r["payload_json"]) for r in rows]

    def save_migration_comparison(self, mig: MigrationComparisonResult) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO migration_comparisons (id, run_id, parity_pass_rate, created_at, payload_json)
                VALUES (?, ?, ?, ?, ?)
                """,
                (mig.id, mig.run_id, mig.parity_pass_rate, mig.created_at, mig.model_dump_json()),
            )
            self._conn.commit()

    def get_migration_comparisons(self, run_id: str | None = None) -> list[MigrationComparisonResult]:
        with self._lock:
            if run_id:
                rows = self._conn.execute(
                    "SELECT payload_json FROM migration_comparisons WHERE run_id = ? ORDER BY created_at DESC",
                    (run_id,),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT payload_json FROM migration_comparisons ORDER BY created_at DESC LIMIT 50"
                ).fetchall()
        return [MigrationComparisonResult.model_validate_json(r["payload_json"]) for r in rows]

    def save_evaluation(self, score: EvaluationScorecard) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO evaluations (
                    eval_id, provider, target_profile, detection_rate, precision_score,
                    recall_score, f1_score, created_at, payload_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    score.eval_id,
                    score.provider,
                    score.target_profile,
                    score.detection_rate,
                    score.precision,
                    score.recall,
                    score.f1_score,
                    score.created_at,
                    score.model_dump_json(),
                ),
            )
            self._conn.commit()

    def get_evaluations(self, limit: int = 50) -> list[EvaluationScorecard]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT payload_json FROM evaluations ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
        return [EvaluationScorecard.model_validate_json(r["payload_json"]) for r in rows]

    def log_audit(self, run_id: str | None, action: str, outcome: str, details: dict[str, Any]) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO audit_logs (run_id, timestamp_utc, action, outcome, details_json) VALUES (?, ?, ?, ?, ?)",
                (run_id, utc_now_iso(), action, outcome, json.dumps(details)),
            )
            self._conn.commit()

    def get_audit_logs(self, run_id: str | None = None, limit: int = 200) -> list[dict[str, Any]]:
        with self._lock:
            if run_id:
                rows = self._conn.execute(
                    "SELECT * FROM audit_logs WHERE run_id = ? ORDER BY id DESC LIMIT ?", (run_id, limit)
                ).fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT * FROM audit_logs ORDER BY id DESC LIMIT ?", (limit,)
                ).fetchall()
        return [
            {
                "id": r["id"],
                "run_id": r["run_id"],
                "timestamp_utc": r["timestamp_utc"],
                "action": r["action"],
                "outcome": r["outcome"],
                "details": json.loads(r["details_json"]),
            }
            for r in rows
        ]
