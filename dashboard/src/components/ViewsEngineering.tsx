"use client";

import React, { useState } from "react";
import { CheckCircle2, Code2, Download, Gauge, GitCompare, Trophy, XCircle } from "lucide-react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import {
  API_BASE,
  EvaluationScorecard,
  MigrationComparisonResult,
  PerformanceRunResult,
} from "@/lib/api";
import { KpiCard, MethodBadge, StatusPill } from "./badges";

/* -------------------------------------------------------------------------- */
/* 5. REGRESSION SUITE VIEW                                                   */
/* -------------------------------------------------------------------------- */
export function RegressionSuiteView({
  files,
  lastExecution,
}: {
  files: Array<{ path: string; content: string }>;
  lastExecution: Record<string, unknown> | null;
}) {
  const [selectedFile, setSelectedFile] = useState<string>(
    files.find((f) => f.path.includes("confirmed-defects"))?.path || files[0]?.path || ""
  );
  const current = files.find((f) => f.path === selectedFile) || files[0];
  const stats = (lastExecution?.stats as Record<string, number> | undefined) || null;
  const passed = stats?.expected ?? 0;
  const failed = stats?.unexpected ?? 0;
  const durationMs = stats?.duration ? Math.round(stats.duration) : 0;

  return (
    <div className="space-y-6">
      <div className="grid grid-cols-1 md:grid-cols-4 gap-4">
        <KpiCard
          label="Generated Suite Files"
          value={files.length}
          sub="Standalone Playwright TypeScript"
          icon={<Code2 className="w-4 h-4 text-sky-400" />}
        />
        <KpiCard
          label="Last Verification Passed"
          value={passed}
          sub={`${failed} failed · Zero AI required`}
          accent="text-emerald-400"
          icon={<CheckCircle2 className="w-4 h-4 text-emerald-400" />}
        />
        <KpiCard
          label="Execution Duration"
          value={durationMs ? `${durationMs}ms` : "—"}
          sub="Deterministic APIRequestContext"
          icon={<Gauge className="w-4 h-4 text-sky-400" />}
        />
        <div className="bg-[#111827] border border-slate-800 rounded-xl p-4 flex flex-col justify-between">
          <div className="text-xs text-slate-400 uppercase font-medium">Download &amp; CI/CD</div>
          <a
            href={`${API_BASE}/api/regression/download`}
            className="mt-2 inline-flex items-center justify-center gap-2 px-3 py-2 rounded-lg bg-sky-600 hover:bg-sky-500 text-xs font-semibold text-white"
          >
            <Download className="w-3.5 h-3.5" /> Download Regression Suite (.zip)
          </a>
        </div>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
        <div className="lg:col-span-4 bg-[#111827] border border-slate-800 rounded-xl overflow-hidden">
          <div className="px-4 py-3 border-b border-slate-800 text-xs font-semibold text-slate-300 uppercase">
            Generated Playwright Project Files
          </div>
          <div className="divide-y divide-slate-800/60">
            {files.map((f) => (
              <button
                key={f.path}
                onClick={() => setSelectedFile(f.path)}
                className={`w-full text-left px-4 py-2.5 text-xs font-mono hover:bg-slate-800/50 ${
                  current?.path === f.path ? "bg-sky-500/15 text-sky-300" : "text-slate-300"
                }`}
              >
                {f.path}
              </button>
            ))}
          </div>
        </div>

        <div className="lg:col-span-8 bg-[#111827] border border-slate-800 rounded-xl overflow-hidden">
          <div className="px-4 py-3 border-b border-slate-800 flex items-center justify-between text-xs">
            <span className="font-mono text-sky-300">{current?.path || "No files generated yet"}</span>
            <span className="text-slate-400">Zero-AI TypeScript Regression Code</span>
          </div>
          <pre className="p-4 bg-slate-950 text-slate-200 text-[11px] font-mono overflow-auto max-h-[520px] leading-relaxed">
            {current?.content || "// Generate a Playwright regression suite from a completed run."}
          </pre>
        </div>
      </div>

      <div className="bg-[#111827] border border-slate-800 rounded-xl p-5">
        <h3 className="text-sm font-semibold text-slate-200 mb-2">GitHub Actions Zero-AI CI/CD Integration</h3>
        <p className="text-xs text-slate-400 mb-3">
          Run the generated suite in CI with zero LLM calls and zero AI API spend:
        </p>
        <pre className="bg-slate-950 border border-slate-800 rounded-lg p-3 text-xs font-mono text-emerald-300 overflow-x-auto">
{`cd regression_suite
npm ci
API_BASE_URL=https://staging-api.example.com npx playwright test`}
        </pre>
      </div>
    </div>
  );
}

/* -------------------------------------------------------------------------- */
/* 6. PERFORMANCE ENGINEERING VIEW (GRAFANA K6)                               */
/* -------------------------------------------------------------------------- */
export function PerformanceView({ runs }: { runs: PerformanceRunResult[] }) {
  const chartData = runs.map((r) => ({
    label: `${r.profile} (${r.vus} VUs)`,
    P50: r.p50_ms,
    P95: r.p95_ms,
    P99: r.p99_ms,
  }));

  return (
    <div className="space-y-6">
      <div className="bg-[#111827] border border-slate-800 rounded-xl p-5">
        <div className="flex items-center justify-between mb-4">
          <div>
            <h3 className="text-sm font-semibold text-slate-100">Grafana k6 Latency Percentiles (P50 / P95 / P99 ms)</h3>
            <p className="text-xs text-slate-400">
              Real measured latency across authorized baseline, load, stress, spike, and endurance profiles.
            </p>
          </div>
          <span className="text-xs font-mono px-2.5 py-1 rounded bg-slate-800 text-sky-300 border border-slate-700">
            Engine: {runs[0]?.engine || "k6"}
          </span>
        </div>
        <div className="h-64">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={chartData}>
              <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
              <XAxis dataKey="label" stroke="#94a3b8" fontSize={11} />
              <YAxis stroke="#94a3b8" fontSize={11} unit="ms" />
              <Tooltip contentStyle={{ backgroundColor: "#0f172a", borderColor: "#334155", color: "#f8fafc" }} />
              <Legend />
              <Bar dataKey="P50" fill="#38bdf8" radius={[4, 4, 0, 0]} />
              <Bar dataKey="P95" fill="#f59e0b" radius={[4, 4, 0, 0]} />
              <Bar dataKey="P99" fill="#f43f5e" radius={[4, 4, 0, 0]} />
            </BarChart>
          </ResponsiveContainer>
        </div>
      </div>

      <div className="bg-[#111827] border border-slate-800 rounded-xl overflow-hidden">
        <div className="px-5 py-3.5 border-b border-slate-800 text-sm font-semibold text-slate-200">
          Performance Test Runs ({runs.length})
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="bg-slate-900/70 text-slate-400 uppercase">
              <tr>
                <th className="px-4 py-3">Profile</th>
                <th className="px-4 py-3">Engine</th>
                <th className="px-4 py-3">Endpoint</th>
                <th className="px-4 py-3">VUs</th>
                <th className="px-4 py-3">RPS</th>
                <th className="px-4 py-3">P50</th>
                <th className="px-4 py-3">P95</th>
                <th className="px-4 py-3">P99</th>
                <th className="px-4 py-3">Error Rate</th>
                <th className="px-4 py-3">SLO</th>
                <th className="px-4 py-3">Regression</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/70">
              {runs.map((r) => (
                <tr key={r.id} className="hover:bg-slate-800/40">
                  <td className="px-4 py-3 font-semibold text-slate-100 uppercase">{r.profile}</td>
                  <td className="px-4 py-3 font-mono text-sky-300">{r.engine}</td>
                  <td className="px-4 py-3 font-mono text-slate-300">{r.endpoint}</td>
                  <td className="px-4 py-3">{r.vus}</td>
                  <td className="px-4 py-3">{r.throughput_rps}</td>
                  <td className="px-4 py-3">{r.p50_ms}ms</td>
                  <td className="px-4 py-3 font-semibold text-amber-300">{r.p95_ms}ms</td>
                  <td className="px-4 py-3 text-rose-300">{r.p99_ms}ms</td>
                  <td className="px-4 py-3">{(r.error_rate * 100).toFixed(2)}%</td>
                  <td className="px-4 py-3"><StatusPill status={r.thresholds_passed ? "PASS" : "FAIL"} /></td>
                  <td className="px-4 py-3">
                    {r.regression_detected ? (
                      <span className="text-rose-400 font-semibold">+{r.baseline_delta_pct}%</span>
                    ) : (
                      <span className="text-emerald-400">Baseline / OK</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}

/* -------------------------------------------------------------------------- */
/* 7. MIGRATION & RESPONSE PARITY VIEW (OASDIFF + RUNTIME)                    */
/* -------------------------------------------------------------------------- */
export function MigrationView({ comparisons }: { comparisons: MigrationComparisonResult[] }) {
  const latest = comparisons[0];
  if (!latest) {
    return (
      <div className="bg-[#111827] border border-slate-800 rounded-xl p-10 text-center text-sm text-slate-400">
        No API migration comparisons recorded yet.
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div className="grid grid-cols-1 md:grid-cols-4 gap-4">
        <KpiCard
          label="Spec Diff Engine"
          value={latest.spec_diff_engine}
          sub="OpenAPI Specification Diff"
          accent="text-sky-300"
          icon={<GitCompare className="w-4 h-4 text-sky-400" />}
        />
        <KpiCard
          label="Breaking Changes"
          value={latest.breaking_changes.length}
          sub={`${latest.non_breaking_changes.length} non-breaking`}
          accent={latest.breaking_changes.length > 0 ? "text-rose-400" : "text-emerald-400"}
        />
        <KpiCard
          label="Runtime Parity Rate"
          value={`${latest.parity_pass_rate}%`}
          sub={`${latest.runtime_comparisons.length} endpoints compared`}
          accent="text-amber-300"
        />
        <KpiCard
          label="Avg Latency Delta"
          value={`${latest.avg_latency_delta_ms}ms`}
          sub="Replacement vs Legacy"
        />
      </div>

      <div className="bg-[#111827] border border-slate-800 rounded-xl p-5 space-y-3">
        <h3 className="text-sm font-semibold text-slate-100">
          OpenAPI Breaking Changes Detected ({latest.spec_diff_engine})
        </h3>
        {latest.breaking_changes.length === 0 ? (
          <p className="text-xs text-emerald-400">Zero breaking specification changes detected.</p>
        ) : (
          <div className="space-y-2">
            {latest.breaking_changes.map((b, idx) => (
              <div key={idx} className="bg-rose-950/30 border border-rose-800/60 rounded-lg p-3 text-xs">
                <div className="font-mono text-rose-300 font-semibold">
                  {String(b.id || "breaking-change")} — {String(b.operation || "")} {String(b.path || "")}
                </div>
                <div className="text-slate-200 mt-1">{String(b.text || JSON.stringify(b))}</div>
              </div>
            ))}
          </div>
        )}
        <div className="text-[11px] text-slate-400 pt-2">
          Dynamic Field Exclusions: <code>{latest.excluded_fields.join(", ")}</code>
        </div>
      </div>

      <div className="bg-[#111827] border border-slate-800 rounded-xl overflow-hidden">
        <div className="px-5 py-3.5 border-b border-slate-800 text-sm font-semibold text-slate-200">
          Runtime Request Parity Matrix ({latest.legacy_base_url} ↔ {latest.replacement_base_url})
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="bg-slate-900/70 text-slate-400 uppercase">
              <tr>
                <th className="px-4 py-3">Endpoint</th>
                <th className="px-4 py-3">Legacy Status</th>
                <th className="px-4 py-3">Replacement Status</th>
                <th className="px-4 py-3">Parity</th>
                <th className="px-4 py-3">Latency Delta</th>
                <th className="px-4 py-3">Detected Differences</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/70">
              {latest.runtime_comparisons.map((c, i) => (
                <tr key={i} className="hover:bg-slate-800/40">
                  <td className="px-4 py-3 flex items-center gap-2">
                    <MethodBadge method={c.method} />
                    <code className="text-slate-100">{c.endpoint}</code>
                  </td>
                  <td className="px-4 py-3">{c.legacy_status}</td>
                  <td className="px-4 py-3">{c.replacement_status}</td>
                  <td className="px-4 py-3">
                    {c.payload_match && c.status_match ? (
                      <span className="inline-flex items-center gap-1 text-emerald-400 font-semibold">
                        <CheckCircle2 className="w-3.5 h-3.5" /> Match
                      </span>
                    ) : (
                      <span className="inline-flex items-center gap-1 text-rose-400 font-semibold">
                        <XCircle className="w-3.5 h-3.5" /> Drift
                      </span>
                    )}
                  </td>
                  <td className="px-4 py-3">{c.latency_delta_ms}ms</td>
                  <td className="px-4 py-3 text-slate-300 font-mono text-[11px]">
                    {c.differences.length ? c.differences.join(" | ") : "—"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}

/* -------------------------------------------------------------------------- */
/* 8. AI BENCHMARKING & EVALUATOR SCORECARDS VIEW                             */
/* -------------------------------------------------------------------------- */
export function BenchmarkingView({ evaluations }: { evaluations: EvaluationScorecard[] }) {
  const chartData = evaluations.map((e) => ({
    name: `${e.provider} (${e.target_profile})`,
    "Detection %": e.detection_rate,
    "Precision %": Math.round(e.precision * 100),
    "F1 %": Math.round(e.f1_score * 100),
    "Regression Pass %": e.regression_pass_rate,
  }));

  return (
    <div className="space-y-6">
      <div className="bg-[#111827] border border-slate-800 rounded-xl p-5">
        <div className="flex items-center justify-between mb-4">
          <div>
            <h3 className="text-sm font-semibold text-slate-100">Independent Evaluator Benchmark Comparison</h3>
            <p className="text-xs text-slate-400">
              100% actual measured scorecards from isolated ground truth (15 seeded Logistics defects + Clean false-positive control).
            </p>
          </div>
          <Trophy className="w-5 h-5 text-amber-400" />
        </div>
        <div className="h-64">
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={chartData}>
              <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
              <XAxis dataKey="name" stroke="#94a3b8" fontSize={11} />
              <YAxis stroke="#94a3b8" fontSize={11} domain={[0, 100]} unit="%" />
              <Tooltip contentStyle={{ backgroundColor: "#0f172a", borderColor: "#334155", color: "#f8fafc" }} />
              <Legend />
              <Bar dataKey="Detection %" fill="#38bdf8" radius={[4, 4, 0, 0]} />
              <Bar dataKey="Precision %" fill="#10b981" radius={[4, 4, 0, 0]} />
              <Bar dataKey="F1 %" fill="#a78bfa" radius={[4, 4, 0, 0]} />
              <Bar dataKey="Regression Pass %" fill="#f59e0b" radius={[4, 4, 0, 0]} />
            </BarChart>
          </ResponsiveContainer>
        </div>
      </div>

      <div className="bg-[#111827] border border-slate-800 rounded-xl overflow-hidden">
        <div className="px-5 py-3.5 border-b border-slate-800 text-sm font-semibold text-slate-200">
          Verified Evaluation Scorecards ({evaluations.length})
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="bg-slate-900/70 text-slate-400 uppercase">
              <tr>
                <th className="px-4 py-3">Provider</th>
                <th className="px-4 py-3">Profile</th>
                <th className="px-4 py-3">Runs</th>
                <th className="px-4 py-3">Detected</th>
                <th className="px-4 py-3">False Pos</th>
                <th className="px-4 py-3">Precision</th>
                <th className="px-4 py-3">Recall</th>
                <th className="px-4 py-3">F1</th>
                <th className="px-4 py-3">Std Dev</th>
                <th className="px-4 py-3">Exec Time</th>
                <th className="px-4 py-3">AI Cost</th>
                <th className="px-4 py-3">Reg Pass</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/70">
              {evaluations.map((e) => (
                <tr key={e.eval_id} className="hover:bg-slate-800/40">
                  <td className="px-4 py-3 font-mono text-sky-300">{e.provider}</td>
                  <td className="px-4 py-3 font-medium text-slate-200">{e.target_profile}</td>
                  <td className="px-4 py-3">{e.runs_count}</td>
                  <td className="px-4 py-3 font-semibold text-emerald-300">
                    {e.seeded_total > 0 ? `${e.seeded_detected}/${e.seeded_total} (${e.detection_rate}%)` : "Clean Control"}
                  </td>
                  <td className="px-4 py-3 font-semibold text-emerald-400">{e.false_positives}</td>
                  <td className="px-4 py-3">{(e.precision * 100).toFixed(1)}%</td>
                  <td className="px-4 py-3">{e.seeded_total > 0 ? `${(e.recall * 100).toFixed(1)}%` : "—"}</td>
                  <td className="px-4 py-3 font-semibold">{e.seeded_total > 0 ? e.f1_score.toFixed(4) : "—"}</td>
                  <td className="px-4 py-3">{e.consistency_std_dev}%</td>
                  <td className="px-4 py-3">{e.execution_time_s}s</td>
                  <td className="px-4 py-3">${e.estimated_cost_usd.toFixed(4)}</td>
                  <td className="px-4 py-3 font-semibold text-amber-300">
                    {e.regression_gen_success ? `${e.regression_pass_rate}%` : "—"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      <div className="bg-[#111827] border border-slate-800 rounded-xl p-4 text-xs text-slate-300">
        <strong className="text-slate-100">Pluggable Multi-Provider Readiness:</strong> Google Gemini (via Google ADK), Anthropic Claude, OpenAI, and local Ollama providers are integrated behind the same deterministic verdict engine and budget reservation ledger. Configure provider keys in <code>.env</code> to run live LLM comparisons side-by-side against this deterministic baseline.
      </div>
    </div>
  );
}
