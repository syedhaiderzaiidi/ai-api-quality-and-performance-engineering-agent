"""Canonical Pydantic v2 data models for the AI API Quality & Performance Engineering Agent."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class TestingMode(str, Enum):
    __test__ = False
    SMOKE = "smoke"
    EXPLORATORY = "exploratory"
    CONTRACT = "contract"
    FULL_REGRESSION = "full_regression"
    AUTH_AUTHZ = "auth_authz"
    MIGRATION_PARITY = "migration_parity"
    WORKFLOW = "workflow"
    PERFORMANCE = "performance"


class ProviderKind(str, Enum):
    DETERMINISTIC = "deterministic"
    GEMINI = "gemini"
    ANTHROPIC = "anthropic"
    OPENAI = "openai"
    OLLAMA = "ollama"


class Severity(str, Enum):
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class Confidence(str, Enum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class Classification(str, Enum):
    CONFIRMED = "confirmed"
    SUSPECTED = "suspected"
    NEEDS_CLARIFICATION = "needs_clarification"


class EvidenceStrength(str, Enum):
    STRONG = "strong"
    MODERATE = "moderate"
    WEAK = "weak"


class ExpectationSource(str, Enum):
    EXPLICIT_SPEC = "explicit_spec"
    BUSINESS_INVARIANT = "business_invariant"
    INFERRED = "inferred"


class ReproductionStatus(str, Enum):
    REPRODUCED = "reproduced"
    NOT_REPRODUCED = "not_reproduced"
    UNSAFE_TO_REPRODUCE = "unsafe_to_reproduce"


class RunStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    STOPPED = "stopped"
    FAILED = "failed"


class ParameterSpec(BaseModel):
    name: str
    location: str  # path | query | header | cookie
    required: bool = False
    schema_def: dict[str, Any] = Field(default_factory=dict)
    description: str = ""


class EndpointSpec(BaseModel):
    id: str
    method: str
    path: str
    summary: str = ""
    description: str = ""
    tags: list[str] = Field(default_factory=list)
    auth_required: bool = False
    auth_scopes: list[str] = Field(default_factory=list)
    parameters: list[ParameterSpec] = Field(default_factory=list)
    request_schema: dict[str, Any] | None = None
    response_schemas: dict[str, dict[str, Any]] = Field(default_factory=dict)
    dependencies: list[str] = Field(default_factory=list)
    risk_score: float = 0.5
    is_destructive: bool = False
    source: str = "openapi"  # openapi | postman | manual


class TestScenario(BaseModel):
    id: str
    endpoint_id: str
    method: str
    path: str
    name: str
    category: str
    owasp_category: str | None = None
    priority: int = 2  # 1=highest, 4=lowest
    risk_score: float = 0.5
    rationale: str = ""
    headers: dict[str, str] = Field(default_factory=dict)
    query_params: dict[str, Any] = Field(default_factory=dict)
    path_params: dict[str, Any] = Field(default_factory=dict)
    body: Any = None
    role: str = "default"
    expected_statuses: list[int] = Field(default_factory=lambda: [200])
    validation_checks: list[str] = Field(default_factory=list)
    workflow_steps: list[dict[str, Any]] = Field(default_factory=list)

    @property
    def family(self) -> str:
        """The kind of check this is: its dedicated check if it has one, otherwise its category."""
        first = self.validation_checks[0] if self.validation_checks else "status"
        return self.category if first == "status" else first


class ValidationCheckResult(BaseModel):
    check_name: str
    passed: bool
    evidence_strength: EvidenceStrength = EvidenceStrength.STRONG
    expectation_source: ExpectationSource = ExpectationSource.EXPLICIT_SPEC
    expected: str = ""
    actual: str = ""
    details: str = ""
    category: str = "contract"
    owasp_category: str | None = None
    severity_hint: Severity = Severity.MEDIUM


class HttpExecutionRecord(BaseModel):
    id: str
    run_id: str
    scenario_id: str
    scenario_name: str = ""
    trace_id: str = ""
    method: str
    path: str
    url: str
    sanitized_request_headers: dict[str, str] = Field(default_factory=dict)
    sanitized_request_body: Any = None
    status_code: int = 0
    sanitized_response_headers: dict[str, str] = Field(default_factory=dict)
    sanitized_response_body: Any = None
    latency_ms: float = 0.0
    timestamp_utc: str = Field(default_factory=utc_now_iso)
    passed: bool = True
    error: str | None = None
    validation_results: list[ValidationCheckResult] = Field(default_factory=list)
    otel_spans: list[dict[str, Any]] = Field(default_factory=list)


class DefectFinding(BaseModel):
    defect_id: str
    run_id: str
    fingerprint: str
    title: str
    category: str
    owasp_category: str | None = None
    severity: Severity
    confidence: Confidence
    classification: Classification
    evidence_strength: EvidenceStrength
    expectation_source: ExpectationSource
    endpoint: str
    method: str
    environment: str
    preconditions: list[str] = Field(default_factory=list)
    reproduction_steps: list[str] = Field(default_factory=list)
    sanitized_request: dict[str, Any] = Field(default_factory=dict)
    sanitized_response: dict[str, Any] = Field(default_factory=dict)
    expected_result: str
    actual_result: str
    business_impact: str
    supporting_evidence: list[str] = Field(default_factory=list)
    reproduction_status: ReproductionStatus = ReproductionStatus.REPRODUCED
    retest_status: str = "open"
    suggested_investigation: str = ""
    trace_id: str = ""
    generated_test_path: str | None = None
    occurrences: int = 1
    created_at: str = Field(default_factory=utc_now_iso)


class PerformanceThreshold(BaseModel):
    max_p95_ms: float = 150.0
    max_p99_ms: float = 300.0
    max_error_rate: float = 0.01
    min_throughput_rps: float = 5.0


class PerformanceRunResult(BaseModel):
    id: str
    run_id: str
    profile: str  # baseline | load | stress | spike | endurance
    engine: str  # k6 | python_async
    target_url: str
    endpoint: str
    method: str = "GET"
    vus: int
    duration_seconds: float
    total_requests: int
    failed_requests: int
    throughput_rps: float
    error_rate: float
    p50_ms: float
    p95_ms: float
    p99_ms: float
    avg_ms: float
    max_ms: float
    thresholds: PerformanceThreshold = Field(default_factory=PerformanceThreshold)
    thresholds_passed: bool = True
    threshold_failures: list[str] = Field(default_factory=list)
    regression_detected: bool = False
    baseline_p95_ms: float | None = None
    baseline_delta_pct: float | None = None
    k6_script_path: str | None = None
    created_at: str = Field(default_factory=utc_now_iso)


class RuntimeParityItem(BaseModel):
    endpoint: str
    method: str
    legacy_status: int
    replacement_status: int
    status_match: bool
    schema_match: bool
    payload_match: bool
    differences: list[str] = Field(default_factory=list)
    legacy_latency_ms: float = 0.0
    replacement_latency_ms: float = 0.0
    latency_delta_ms: float = 0.0


class MigrationComparisonResult(BaseModel):
    id: str
    run_id: str
    legacy_base_url: str
    replacement_base_url: str
    spec_diff_engine: str  # oasdiff | python_structural
    breaking_changes: list[dict[str, Any]] = Field(default_factory=list)
    non_breaking_changes: list[dict[str, Any]] = Field(default_factory=list)
    runtime_comparisons: list[RuntimeParityItem] = Field(default_factory=list)
    excluded_fields: list[str] = Field(default_factory=list)
    parity_pass_rate: float = 1.0
    avg_latency_delta_ms: float = 0.0
    created_at: str = Field(default_factory=utc_now_iso)


class RunConfig(BaseModel):
    target_base_url: str
    openapi_url: str | None = None
    openapi_file: str | None = None
    postman_file: str | None = None
    manual_endpoints: list[dict[str, Any]] = Field(default_factory=list)
    mode: TestingMode = TestingMode.EXPLORATORY
    provider: ProviderKind = ProviderKind.DETERMINISTIC
    model_name: str | None = None
    environment: str = "local"
    allowed_hosts: list[str] = Field(default_factory=lambda: ["localhost", "127.0.0.1"])
    read_only: bool = False
    allow_destructive: bool = False
    max_requests: int = 150
    max_time_seconds: float = 180.0
    max_concurrency: int = 4
    max_cost_usd: float = 0.50
    rate_limit_rps: float = 30.0
    response_time_threshold_ms: float = 500.0
    credentials: dict[str, dict[str, str]] = Field(default_factory=dict)
    secondary_base_url: str | None = None
    parity_excluded_fields: list[str] = Field(
        default_factory=lambda: ["clearance_id", "shipment_id", "tracking_number", "created_at", "updated_at", "timestamp", "request_id", "trace_id"]
    )
    telemetry_base_url: str | None = None
    run_schemathesis: bool = True
    run_performance_check: bool = True
    custom_instructions: str = ""
    focus_paths: list[str] = Field(default_factory=list)
    exclude_paths: list[str] = Field(default_factory=list)
    custom_headers: dict[str, str] = Field(default_factory=dict)
    custom_assertions: list[dict[str, Any]] = Field(default_factory=list)


class SkippedCheck(BaseModel):
    """Planned scenarios of one kind that gave no verdict, and why."""

    check: str
    reason: str
    skipped: int
    planned: int

    def describe(self) -> str:
        return f"{self.check}: {self.skipped} of {self.planned} gave no result ({self.reason})"


class RunSummary(BaseModel):
    run_id: str
    status: RunStatus
    mode: TestingMode
    provider: ProviderKind
    model_name: str = ""
    target_base_url: str
    environment: str = "local"
    started_at: str = Field(default_factory=utc_now_iso)
    finished_at: str | None = None
    duration_seconds: float = 0.0
    endpoints_discovered: int = 0
    endpoints_tested: int = 0
    coverage_pct: float = 0.0
    total_requests: int = 0
    duplicate_requests: int = 0
    passed_checks: int = 0
    failed_checks: int = 0
    pass_rate: float = 0.0
    confirmed_defects: int = 0
    suspected_defects: int = 0
    tokens_used: int = 0
    estimated_cost_usd: float = 0.0
    regression_tests_generated: int = 0
    error_message: str | None = None
    skipped_checks: list[SkippedCheck] = Field(default_factory=list)


class EvaluationScorecard(BaseModel):
    eval_id: str
    run_ids: list[str]
    provider: str
    model_name: str = ""
    target_profile: str
    runs_count: int = 1
    confirmed_defects: int = 0
    suspected_defects: int = 0
    seeded_total: int = 0
    seeded_detected: int = 0
    detected_defect_ids: list[str] = Field(default_factory=list)
    missed_defect_ids: list[str] = Field(default_factory=list)
    false_positives: int = 0
    detection_rate: float = 0.0
    precision: float = 0.0
    recall: float = 0.0
    f1_score: float = 0.0
    endpoint_coverage: float = 0.0
    method_coverage: float = 0.0
    scenario_coverage: float = 0.0
    total_requests: int = 0
    duplicate_requests: int = 0
    execution_time_s: float = 0.0
    tokens_used: int = 0
    estimated_cost_usd: float = 0.0
    cost_per_confirmed_defect: float = 0.0
    regression_gen_success: bool = False
    regression_pass_rate: float = 0.0
    consistency_std_dev: float = 0.0
    created_at: str = Field(default_factory=utc_now_iso)
