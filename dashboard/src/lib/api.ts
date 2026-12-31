export const API_BASE = process.env.NEXT_PUBLIC_API_URL || "http://127.0.0.1:8100";

export interface RunSummary {
  run_id: string;
  status: string;
  mode: string;
  provider: string;
  model_name: string;
  target_base_url: string;
  environment: string;
  started_at: string;
  finished_at?: string | null;
  duration_seconds: number;
  endpoints_discovered: number;
  endpoints_tested: number;
  coverage_pct: number;
  total_requests: number;
  duplicate_requests: number;
  passed_checks: number;
  failed_checks: number;
  pass_rate: number;
  confirmed_defects: number;
  suspected_defects: number;
  tokens_used: number;
  estimated_cost_usd: number;
  regression_tests_generated: number;
  error_message?: string | null;
  skipped_checks?: { check: string; reason: string; skipped: number; planned: number }[];
}

export interface OverviewData {
  latest_run: RunSummary | null;
  total_runs: number;
  total_endpoints_discovered: number;
  endpoints_tested: number;
  coverage_pct: number;
  confirmed_defects: number;
  suspected_defects: number;
  total_confirmed_all_runs: number;
  total_suspected_all_runs: number;
  pass_rate: number;
  execution_time_s: number;
  ai_cost_usd: number;
  active_run_ids: string[];
  recent_runs: RunSummary[];
  performance_runs_count: number;
  migration_comparisons_count: number;
  evaluations_count: number;
}

export interface EndpointSpec {
  id: string;
  method: string;
  path: string;
  summary: string;
  tags: string[];
  auth_required: boolean;
  risk_score: number;
  is_destructive: boolean;
  source: string;
  dependencies: string[];
  request_schema?: Record<string, unknown> | null;
  response_schemas: Record<string, Record<string, unknown>>;
}

export interface HttpExecutionRecord {
  id: string;
  run_id: string;
  scenario_id: string;
  scenario_name: string;
  trace_id: string;
  method: string;
  path: string;
  url: string;
  sanitized_request_headers: Record<string, string>;
  sanitized_request_body: unknown;
  status_code: number;
  sanitized_response_headers: Record<string, string>;
  sanitized_response_body: unknown;
  latency_ms: number;
  timestamp_utc: string;
  passed: boolean;
  error?: string | null;
  otel_spans: Array<{ name: string; status: string; duration_ms: number; status_description?: string }>;
}

export interface DefectFinding {
  defect_id: string;
  run_id: string;
  fingerprint: string;
  title: string;
  category: string;
  owasp_category?: string | null;
  severity: "critical" | "high" | "medium" | "low";
  confidence: "high" | "medium" | "low";
  classification: "confirmed" | "suspected" | "needs_clarification";
  evidence_strength: string;
  expectation_source: string;
  endpoint: string;
  method: string;
  environment: string;
  preconditions: string[];
  reproduction_steps: string[];
  sanitized_request: Record<string, unknown>;
  sanitized_response: Record<string, unknown>;
  expected_result: string;
  actual_result: string;
  business_impact: string;
  supporting_evidence: string[];
  reproduction_status: string;
  retest_status: string;
  suggested_investigation: string;
  trace_id: string;
  generated_test_path?: string | null;
  occurrences: number;
  created_at: string;
}

export interface PerformanceRunResult {
  id: string;
  run_id: string;
  profile: string;
  engine: string;
  target_url: string;
  endpoint: string;
  method: string;
  vus: number;
  duration_seconds: number;
  total_requests: number;
  failed_requests: number;
  throughput_rps: number;
  error_rate: number;
  p50_ms: number;
  p95_ms: number;
  p99_ms: number;
  avg_ms: number;
  max_ms: number;
  thresholds_passed: boolean;
  threshold_failures: string[];
  regression_detected: boolean;
  baseline_p95_ms?: number | null;
  baseline_delta_pct?: number | null;
  created_at: string;
}

export interface MigrationComparisonResult {
  id: string;
  run_id: string;
  legacy_base_url: string;
  replacement_base_url: string;
  spec_diff_engine: string;
  breaking_changes: Array<Record<string, unknown>>;
  non_breaking_changes: Array<Record<string, unknown>>;
  runtime_comparisons: Array<{
    endpoint: string;
    method: string;
    legacy_status: number;
    replacement_status: number;
    status_match: boolean;
    schema_match: boolean;
    payload_match: boolean;
    differences: string[];
    legacy_latency_ms: number;
    replacement_latency_ms: number;
    latency_delta_ms: number;
  }>;
  excluded_fields: string[];
  parity_pass_rate: number;
  avg_latency_delta_ms: number;
  created_at: string;
}

export interface EvaluationScorecard {
  eval_id: string;
  run_ids: string[];
  provider: string;
  model_name: string;
  target_profile: string;
  runs_count: number;
  confirmed_defects: number;
  suspected_defects: number;
  seeded_total: number;
  seeded_detected: number;
  detected_defect_ids: string[];
  missed_defect_ids: string[];
  false_positives: number;
  detection_rate: number;
  precision: number;
  recall: number;
  f1_score: number;
  endpoint_coverage: number;
  method_coverage: number;
  scenario_coverage: number;
  total_requests: number;
  duplicate_requests: number;
  execution_time_s: number;
  tokens_used: number;
  estimated_cost_usd: number;
  cost_per_confirmed_defect: number;
  regression_gen_success: boolean;
  regression_pass_rate: number;
  consistency_std_dev: number;
  created_at: string;
}

export interface StackComponent {
  name: string;
  category: string;
  version: string;
  license: string;
  status: string;
  purpose: string;
}

export interface SystemStackInfo {
  runtime: string;
  components: StackComponent[];
}

export async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, {
    ...init,
    headers: { "Content-Type": "application/json", ...(init?.headers || {}) },
    cache: "no-store",
  });
  if (!res.ok) {
    throw new Error(`API ${path} failed (${res.status}): ${await res.text()}`);
  }
  return res.json();
}
