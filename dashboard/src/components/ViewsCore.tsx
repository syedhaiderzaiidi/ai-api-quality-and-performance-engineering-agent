"use client";

import React, { useEffect, useState } from "react";
import {
  Activity,
  AlertTriangle,
  CheckCircle2,
  Clock,
  Cpu,
  Download,
  Lock,
  Play,
  ShieldAlert,
  Square,
  Target,
  Unlock,
} from "lucide-react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import {
  API_BASE,
  DefectFinding,
  EndpointSpec,
  HttpExecutionRecord,
  OverviewData,
  RunSummary,
  apiFetch,
} from "@/lib/api";
import { KpiCard, MethodBadge, SeverityBadge, StatusPill } from "./badges";

/* -------------------------------------------------------------------------- */
/* 1. OVERVIEW VIEW                                                           */
/* -------------------------------------------------------------------------- */
export function OverviewView({
  overview,
  defects,
  selectedRun,
  onSelectRun,
  onJumpToDefects,
}: {
  overview: OverviewData | null;
  defects: DefectFinding[];
  selectedRun: RunSummary | null;
  onSelectRun: (runId: string) => void;
  onJumpToDefects: () => void;
}) {
  const activeRun = selectedRun || overview?.latest_run || null;

  const sevCounts = ["critical", "high", "medium", "low"].map((sev) => ({
    severity: sev.toUpperCase(),
    count: defects.filter((d) => d.severity === sev).length,
  }));

  const catMap: Record<string, number> = {};
  for (const d of defects) {
    catMap[d.category] = (catMap[d.category] || 0) + 1;
  }
  const catData = Object.entries(catMap)
    .map(([name, count]) => ({ name: name.replaceAll("_", " "), count }))
    .sort((a, b) => b.count - a.count)
    .slice(0, 8);

  return (
    <div className="space-y-6">
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
        <KpiCard
          label="Endpoints Discovered"
          value={activeRun?.endpoints_discovered ?? overview?.total_endpoints_discovered ?? 0}
          sub={`${activeRun?.endpoints_tested ?? overview?.endpoints_tested ?? 0} tested in selected run`}
          icon={<Target className="w-4 h-4 text-sky-400" />}
        />
        <KpiCard
          label="Endpoint Coverage"
          value={`${activeRun?.coverage_pct ?? overview?.coverage_pct ?? 0}%`}
          sub={`${activeRun?.total_requests ?? 0} requests (${activeRun?.duplicate_requests ?? 0} dup)`}
          accent="text-sky-300"
          icon={<Activity className="w-4 h-4 text-sky-400" />}
        />
        <KpiCard
          label="Confirmed Defects"
          value={activeRun?.confirmed_defects ?? overview?.confirmed_defects ?? 0}
          sub={`${activeRun?.suspected_defects ?? overview?.suspected_defects ?? 0} suspected`}
          accent={(activeRun?.confirmed_defects ?? 0) > 0 ? "text-rose-400" : "text-emerald-400"}
          icon={<ShieldAlert className="w-4 h-4 text-rose-400" />}
        />
        <KpiCard
          label="Check Pass Rate"
          value={`${activeRun?.pass_rate ?? overview?.pass_rate ?? 0}%`}
          sub={`${activeRun?.passed_checks ?? 0} passed / ${activeRun?.failed_checks ?? 0} failed`}
          accent="text-emerald-300"
          icon={<CheckCircle2 className="w-4 h-4 text-emerald-400" />}
        />
        <KpiCard
          label="Execution Time"
          value={`${activeRun?.duration_seconds ?? overview?.execution_time_s ?? 0}s`}
          sub={`Mode: ${activeRun?.mode ?? "—"}`}
          icon={<Clock className="w-4 h-4 text-slate-400" />}
        />
        <KpiCard
          label="AI Cost (All Runs)"
          value={`$${(overview?.ai_cost_usd ?? 0).toFixed(4)}`}
          sub={`Provider: ${activeRun?.provider ?? "deterministic"}`}
          accent="text-emerald-300"
          icon={<Cpu className="w-4 h-4 text-emerald-400" />}
        />
        <KpiCard
          label="Performance Runs (k6)"
          value={overview?.performance_runs_count ?? 0}
          sub="Baseline, Load & Spike"
          icon={<Activity className="w-4 h-4 text-amber-400" />}
        />
        <KpiCard
          label="Migration Comparisons"
          value={overview?.migration_comparisons_count ?? 0}
          sub="oasdiff + Runtime Parity"
          icon={<AlertTriangle className="w-4 h-4 text-violet-400" />}
        />
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <div className="bg-[#111827] border border-slate-800 rounded-xl p-5">
          <div className="flex items-center justify-between mb-4">
            <h3 className="text-sm font-semibold text-slate-200">Defects by Severity (Selected Run)</h3>
            <button
              onClick={onJumpToDefects}
              className="text-xs text-sky-400 hover:text-sky-300 font-medium"
            >
              Open Defect Center →
            </button>
          </div>
          <div className="h-56">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={sevCounts}>
                <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                <XAxis dataKey="severity" stroke="#94a3b8" fontSize={11} />
                <YAxis stroke="#94a3b8" fontSize={11} allowDecimals={false} />
                <Tooltip contentStyle={{ backgroundColor: "#0f172a", borderColor: "#334155", color: "#f8fafc" }} />
                <Bar dataKey="count" fill="#f43f5e" radius={[6, 6, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>

        <div className="bg-[#111827] border border-slate-800 rounded-xl p-5">
          <h3 className="text-sm font-semibold text-slate-200 mb-4">Top Defect Categories (Selected Run)</h3>
          <div className="h-56">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={catData} layout="vertical" margin={{ left: 20 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                <XAxis type="number" stroke="#94a3b8" fontSize={11} allowDecimals={false} />
                <YAxis type="category" dataKey="name" stroke="#94a3b8" fontSize={11} width={140} />
                <Tooltip contentStyle={{ backgroundColor: "#0f172a", borderColor: "#334155", color: "#f8fafc" }} />
                <Bar dataKey="count" fill="#38bdf8" radius={[0, 6, 6, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>
      </div>

      <div className="bg-[#111827] border border-slate-800 rounded-xl overflow-hidden">
        <div className="px-5 py-3.5 border-b border-slate-800 flex items-center justify-between">
          <h3 className="text-sm font-semibold text-slate-200">Recent Autonomous Executions (SQLite History)</h3>
          <span className="text-xs text-slate-400">Click any run to inspect endpoints & defects</span>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="bg-slate-900/70 text-slate-400 uppercase tracking-wider">
              <tr>
                <th className="px-4 py-3">Run ID</th>
                <th className="px-4 py-3">Environment</th>
                <th className="px-4 py-3">Mode</th>
                <th className="px-4 py-3">Provider</th>
                <th className="px-4 py-3">Coverage</th>
                <th className="px-4 py-3">Confirmed</th>
                <th className="px-4 py-3">Pass Rate</th>
                <th className="px-4 py-3">Duration</th>
                <th className="px-4 py-3">Status</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/70">
              {(overview?.recent_runs || []).map((r) => (
                <tr
                  key={r.run_id}
                  onClick={() => onSelectRun(r.run_id)}
                  className={`cursor-pointer hover:bg-slate-800/50 transition-colors ${
                    activeRun?.run_id === r.run_id ? "bg-sky-500/10" : ""
                  }`}
                >
                  <td className="px-4 py-3 font-mono text-sky-300">{r.run_id}</td>
                  <td className="px-4 py-3 text-slate-200">{r.environment}</td>
                  <td className="px-4 py-3 text-slate-300">{r.mode}</td>
                  <td className="px-4 py-3 text-slate-300">{r.provider}</td>
                  <td className="px-4 py-3">{r.coverage_pct}%</td>
                  <td className="px-4 py-3 font-semibold text-rose-300">{r.confirmed_defects}</td>
                  <td className="px-4 py-3">{r.pass_rate}%</td>
                  <td className="px-4 py-3">{r.duration_seconds}s</td>
                  <td className="px-4 py-3"><StatusPill status={r.status} /></td>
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
/* 2. LIVE EXECUTION VIEW (SSE STREAMING + EMERGENCY STOP)                    */
/* -------------------------------------------------------------------------- */
export function LiveExecutionView({
  onRunFinished,
}: {
  onRunFinished: (runId: string) => void;
}) {
  const [targetUrl, setTargetUrl] = useState("http://127.0.0.1:8200");
  const [mode, setMode] = useState("exploratory");
  const [provider, setProvider] = useState("deterministic");
  const [readOnly, setReadOnly] = useState(false);
  const [maxRequests, setMaxRequests] = useState(150);
  const [activeRunId, setActiveRunId] = useState<string | null>(null);
  const [isRunning, setIsRunning] = useState(false);
  const [events, setEvents] = useState<Array<Record<string, unknown>>>([]);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!activeRunId) return;
    const es = new EventSource(`${API_BASE}/api/runs/${activeRunId}/events`);
    es.onmessage = (msg) => {
      try {
        const parsed = JSON.parse(msg.data);
        setEvents((prev) => [...prev.slice(-149), parsed]);
        if (parsed.type === "run_finished" || parsed.type === "emergency_stop") {
          setIsRunning(false);
          es.close();
          onRunFinished(activeRunId);
        }
      } catch {
        // ignore keep-alive
      }
    };
    es.onerror = () => {
      setIsRunning(false);
      es.close();
    };
    return () => es.close();
  }, [activeRunId, onRunFinished]);

  const startLiveRun = async () => {
    setError(null);
    setEvents([]);
    try {
      const host = new URL(targetUrl).hostname;
      const res = await apiFetch<{ run_id: string }>("/api/runs", {
        method: "POST",
        body: JSON.stringify({
          target_base_url: targetUrl,
          mode,
          provider,
          environment: "live-dashboard",
          allowed_hosts: Array.from(new Set(["localhost", "127.0.0.1", host])),
          read_only: readOnly,
          max_requests: maxRequests,
          run_schemathesis: false,
        }),
      });
      setActiveRunId(res.run_id);
      setIsRunning(true);
    } catch (e) {
      setError(String(e));
    }
  };

  const triggerStop = async () => {
    if (!activeRunId) return;
    await apiFetch(`/api/runs/${activeRunId}/stop`, { method: "POST" });
    setIsRunning(false);
  };

  const latestScenario = [...events].reverse().find((e) => e.type === "scenario_start");
  const budgetSnap = (latestScenario?.budget as Record<string, number> | undefined) || null;
  const reqPct = budgetSnap ? Math.min(100, Math.round((budgetSnap.requests_used / Math.max(1, budgetSnap.max_requests)) * 100)) : 0;

  return (
    <div className="space-y-6">
      <div className="bg-[#111827] border border-slate-800 rounded-xl p-5">
        <div className="flex flex-wrap items-center justify-between gap-4 mb-4">
          <div>
            <h3 className="text-base font-semibold text-slate-100">Launch Autonomous API Exploration</h3>
            <p className="text-xs text-slate-400">
              Code-enforced host allowlist, rate limits, secret redaction, and hard budget caps apply to every run.
            </p>
          </div>
          <div className="flex gap-2">
            <button
              onClick={startLiveRun}
              disabled={isRunning}
              className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-sky-600 hover:bg-sky-500 disabled:opacity-50 text-xs font-semibold text-white"
            >
              <Play className="w-3.5 h-3.5" /> Start Execution
            </button>
            <button
              onClick={triggerStop}
              disabled={!isRunning}
              className="inline-flex items-center gap-2 px-4 py-2 rounded-lg bg-rose-600 hover:bg-rose-500 disabled:opacity-40 text-xs font-semibold text-white"
            >
              <Square className="w-3.5 h-3.5" /> Emergency Stop
            </button>
          </div>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-5 gap-3 text-xs">
          <div className="md:col-span-2">
            <label className="block text-slate-400 mb-1">Authorized Target Base URL</label>
            <input
              value={targetUrl}
              onChange={(e) => setTargetUrl(e.target.value)}
              className="w-full bg-slate-900 border border-slate-700 rounded-lg px-3 py-2 text-slate-100 font-mono"
            />
          </div>
          <div>
            <label className="block text-slate-400 mb-1">Testing Mode</label>
            <select
              value={mode}
              onChange={(e) => setMode(e.target.value)}
              className="w-full bg-slate-900 border border-slate-700 rounded-lg px-3 py-2 text-slate-100"
            >
              <option value="exploratory">Autonomous Exploratory</option>
              <option value="smoke">API Smoke</option>
              <option value="contract">Contract (Schemathesis)</option>
              <option value="auth_authz">Auth &amp; AuthZ (OWASP)</option>
              <option value="workflow">Multi-Endpoint Workflow</option>
              <option value="full_regression">Full API Regression</option>
            </select>
          </div>
          <div>
            <label className="block text-slate-400 mb-1">AI Provider</label>
            <select
              value={provider}
              onChange={(e) => setProvider(e.target.value)}
              className="w-full bg-slate-900 border border-slate-700 rounded-lg px-3 py-2 text-slate-100"
            >
              <option value="deterministic">Deterministic Baseline ($0)</option>
              <option value="gemini">Google Gemini (ADK)</option>
              <option value="anthropic">Anthropic Claude</option>
              <option value="openai">OpenAI</option>
              <option value="ollama">Ollama Local ($0)</option>
            </select>
          </div>
          <div>
            <label className="block text-slate-400 mb-1">Max Requests / Read-Only</label>
            <div className="flex items-center gap-2">
              <input
                type="number"
                value={maxRequests}
                onChange={(e) => setMaxRequests(Number(e.target.value))}
                className="w-20 bg-slate-900 border border-slate-700 rounded-lg px-2 py-2 text-slate-100"
              />
              <label className="inline-flex items-center gap-1.5 text-slate-300 cursor-pointer">
                <input type="checkbox" checked={readOnly} onChange={(e) => setReadOnly(e.target.checked)} />
                Read-Only
              </label>
            </div>
          </div>
        </div>
        {error && <div className="mt-3 text-xs text-rose-400 bg-rose-950/40 border border-rose-800 rounded p-2">{error}</div>}
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        <div className="bg-[#111827] border border-slate-800 rounded-xl p-4">
          <div className="text-xs text-slate-400 uppercase mb-1">Current Agent Activity</div>
          <div className="text-sm font-semibold text-slate-100">
            {isRunning
              ? String(latestScenario?.name || "Running autonomous workflow...")
              : activeRunId
              ? `Run ${activeRunId} completed`
              : "Idle — ready to execute"}
          </div>
          {latestScenario && (
            <div className="mt-2 flex items-center gap-2">
              <MethodBadge method={String(latestScenario.method || "GET")} />
              <code className="text-xs text-sky-300">{String(latestScenario.path || "")}</code>
            </div>
          )}
        </div>
        <div className="bg-[#111827] border border-slate-800 rounded-xl p-4 lg:col-span-2">
          <div className="flex justify-between text-xs text-slate-400 mb-2">
            <span>Execution Budget Consumption</span>
            <span>
              {budgetSnap ? `${budgetSnap.requests_used} / ${budgetSnap.max_requests} reqs · $${budgetSnap.settled_cost_usd.toFixed(4)} / $${budgetSnap.max_cost_usd}` : "0 / " + maxRequests + " reqs"}
            </span>
          </div>
          <div className="w-full h-2.5 bg-slate-800 rounded-full overflow-hidden">
            <div className="h-full bg-sky-500 transition-all" style={{ width: `${reqPct}%` }} />
          </div>
        </div>
      </div>

      <div className="bg-[#111827] border border-slate-800 rounded-xl overflow-hidden">
        <div className="px-5 py-3 border-b border-slate-800 text-xs font-semibold text-slate-300 uppercase tracking-wider">
          Live Execution Timeline ({events.length} events)
        </div>
        <div className="max-h-96 overflow-y-auto divide-y divide-slate-800/60 font-mono text-xs">
          {events.length === 0 ? (
            <div className="p-6 text-slate-500 text-center">
              Start an execution above to stream live agent phases, HTTP probes, policy checks, and decisions via SSE.
            </div>
          ) : (
            events.map((ev, i) => (
              <div key={i} className="px-4 py-2.5 flex items-center gap-3 hover:bg-slate-900/50">
                <span className="text-slate-500 shrink-0">{String(ev.timestamp || "").slice(11, 19)}</span>
                <StatusPill status={String(ev.type || "event")} />
                <span className="text-slate-200 truncate">
                  {String(ev.message || ev.name || ev.reason || JSON.stringify(ev).slice(0, 140))}
                </span>
              </div>
            ))
          )}
        </div>
      </div>
    </div>
  );
}

/* -------------------------------------------------------------------------- */
/* 3. API EXPLORER VIEW                                                       */
/* -------------------------------------------------------------------------- */
export function ApiExplorerView({
  endpoints,
  executions,
}: {
  endpoints: EndpointSpec[];
  executions: HttpExecutionRecord[];
}) {
  const [selectedEp, setSelectedEp] = useState<EndpointSpec | null>(null);
  const [selectedExec, setSelectedExec] = useState<HttpExecutionRecord | null>(null);

  const testedSet = new Set(executions.map((e) => `${e.method}:${e.path}`));
  const isEpTested = (ep: EndpointSpec) =>
    executions.some(
      (ex) =>
        ex.method === ep.method &&
        (ex.path === ep.path || (ep.path.includes("{") && ex.path.startsWith(ep.path.split("{")[0])))
    );

  return (
    <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
      <div className="lg:col-span-7 bg-[#111827] border border-slate-800 rounded-xl overflow-hidden">
        <div className="px-5 py-3.5 border-b border-slate-800 flex items-center justify-between">
          <h3 className="text-sm font-semibold text-slate-200">Discovered Endpoint Inventory ({endpoints.length})</h3>
          <span className="text-xs text-slate-400">{testedSet.size} unique concrete paths executed</span>
        </div>
        <div className="max-h-[640px] overflow-y-auto divide-y divide-slate-800/70">
          {endpoints.map((ep) => {
            const tested = isEpTested(ep);
            return (
              <div
                key={ep.id}
                onClick={() => setSelectedEp(ep)}
                className={`px-4 py-3 cursor-pointer hover:bg-slate-800/50 transition-colors flex items-center justify-between gap-3 ${
                  selectedEp?.id === ep.id ? "bg-sky-500/10" : ""
                }`}
              >
                <div className="flex items-center gap-2.5 min-w-0">
                  <MethodBadge method={ep.method} />
                  <span className="font-mono text-xs text-slate-100 truncate">{ep.path}</span>
                </div>
                <div className="flex items-center gap-2 shrink-0">
                  {ep.auth_required ? (
                    <Lock className="w-3.5 h-3.5 text-amber-400" aria-label="Auth required" />
                  ) : (
                    <Unlock className="w-3.5 h-3.5 text-slate-500" aria-label="Public endpoint" />
                  )}
                  <span className="text-[11px] text-slate-400">Risk {Math.round(ep.risk_score * 100)}</span>
                  <span
                    className={`w-2 h-2 rounded-full ${tested ? "bg-emerald-400" : "bg-slate-600"}`}
                    title={tested ? "Tested" : "Not tested"}
                  />
                </div>
              </div>
            );
          })}
        </div>
      </div>

      <div className="lg:col-span-5 space-y-4">
        <div className="bg-[#111827] border border-slate-800 rounded-xl p-4">
          <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-400 mb-3">
            Schema &amp; Contract Inspector
          </h4>
          {selectedEp ? (
            <div className="space-y-3 text-xs">
              <div className="flex items-center gap-2">
                <MethodBadge method={selectedEp.method} />
                <code className="text-sky-300 font-semibold">{selectedEp.path}</code>
              </div>
              <p className="text-slate-300">{selectedEp.summary}</p>
              <div className="text-slate-400">
                Auth: <strong className="text-slate-200">{selectedEp.auth_required ? "Required" : "Public"}</strong> · Source:{" "}
                <strong className="text-slate-200">{selectedEp.source}</strong>
              </div>
              {selectedEp.request_schema && (
                <div>
                  <div className="text-slate-400 mb-1">Request JSON Schema</div>
                  <pre className="bg-slate-950 border border-slate-800 rounded p-2.5 overflow-auto max-h-40 text-[11px] text-emerald-300">
                    {JSON.stringify(selectedEp.request_schema, null, 2)}
                  </pre>
                </div>
              )}
              <div>
                <div className="text-slate-400 mb-1">Response Schemas</div>
                <pre className="bg-slate-950 border border-slate-800 rounded p-2.5 overflow-auto max-h-40 text-[11px] text-sky-300">
                  {JSON.stringify(selectedEp.response_schemas, null, 2)}
                </pre>
              </div>
            </div>
          ) : (
            <p className="text-xs text-slate-500">Select an endpoint on the left to inspect its OpenAPI schema and auth contract.</p>
          )}
        </div>

        <div className="bg-[#111827] border border-slate-800 rounded-xl p-4">
          <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-400 mb-3">
            Sanitized Execution History ({executions.length})
          </h4>
          <div className="max-h-60 overflow-y-auto divide-y divide-slate-800/60 text-xs">
            {executions.slice(0, 40).map((ex) => (
              <div
                key={ex.id}
                onClick={() => setSelectedExec(ex)}
                className="py-2 cursor-pointer hover:bg-slate-800/40 px-2 rounded flex items-center justify-between gap-2"
              >
                <div className="flex items-center gap-2 min-w-0">
                  <MethodBadge method={ex.method} />
                  <span className="font-mono text-slate-200 truncate">{ex.path}</span>
                </div>
                <div className="flex items-center gap-2 shrink-0">
                  <span className={ex.status_code >= 400 ? "text-amber-300" : "text-emerald-300"}>{ex.status_code}</span>
                  <span className="text-slate-500">{ex.latency_ms}ms</span>
                </div>
              </div>
            ))}
          </div>
          {selectedExec && (
            <div className="mt-3 pt-3 border-t border-slate-800 space-y-2 text-[11px]">
              <div className="flex justify-between text-slate-400">
                <span>Trace: {selectedExec.trace_id || "N/A"}</span>
                <span>OTel Spans: {selectedExec.otel_spans.length}</span>
              </div>
              <pre className="bg-slate-950 border border-slate-800 rounded p-2 overflow-auto max-h-36 text-slate-200">
                {JSON.stringify(selectedExec.sanitized_response_body, null, 2)}
              </pre>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

/* -------------------------------------------------------------------------- */
/* 4. DEFECT CENTER VIEW (FILTERS + FULL BUG CARDS + 6-FORMAT EXPORTS)        */
/* -------------------------------------------------------------------------- */
export function DefectCenterView({
  runId,
  defects,
  onRetestUpdated,
}: {
  runId: string | null;
  defects: DefectFinding[];
  onRetestUpdated: () => void;
}) {
  const [sevFilter, setSevFilter] = useState("all");
  const [classFilter, setClassFilter] = useState("all");
  const [expandedId, setExpandedId] = useState<string | null>(defects[0]?.defect_id || null);

  const filtered = defects.filter((d) => {
    if (sevFilter !== "all" && d.severity !== sevFilter) return false;
    if (classFilter !== "all" && d.classification !== classFilter) return false;
    return true;
  });

  const handleRetestChange = async (defectId: string, status: string) => {
    await apiFetch(`/api/defects/${defectId}/retest`, {
      method: "PATCH",
      body: JSON.stringify({ retest_status: status }),
    });
    onRetestUpdated();
  };

  const exportFormats = [
    { id: "html", label: "HTML" },
    { id: "pdf", label: "PDF" },
    { id: "json", label: "JSON" },
    { id: "csv", label: "CSV" },
    { id: "markdown", label: "Markdown" },
    { id: "jira", label: "Jira JSON" },
  ];

  return (
    <div className="space-y-4">
      <div className="bg-[#111827] border border-slate-800 rounded-xl p-4 flex flex-wrap items-center justify-between gap-4">
        <div className="flex flex-wrap items-center gap-3 text-xs">
          <div className="flex items-center gap-1.5">
            <span className="text-slate-400">Severity:</span>
            {["all", "critical", "high", "medium", "low"].map((s) => (
              <button
                key={s}
                onClick={() => setSevFilter(s)}
                className={`px-2.5 py-1 rounded-md capitalize ${
                  sevFilter === s ? "bg-sky-600 text-white" : "bg-slate-800 text-slate-300 hover:bg-slate-700"
                }`}
              >
                {s}
              </button>
            ))}
          </div>
          <div className="flex items-center gap-1.5">
            <span className="text-slate-400">Classification:</span>
            {["all", "confirmed", "suspected"].map((c) => (
              <button
                key={c}
                onClick={() => setClassFilter(c)}
                className={`px-2.5 py-1 rounded-md capitalize ${
                  classFilter === c ? "bg-sky-600 text-white" : "bg-slate-800 text-slate-300 hover:bg-slate-700"
                }`}
              >
                {c}
              </button>
            ))}
          </div>
        </div>

        {runId && (
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="text-xs text-slate-400 mr-1 inline-flex items-center gap-1">
              <Download className="w-3.5 h-3.5" /> Export:
            </span>
            {exportFormats.map((f) => (
              <a
                key={f.id}
                href={`${API_BASE}/api/reports/${runId}/${f.id}`}
                target="_blank"
                rel="noreferrer"
                className="px-2.5 py-1 rounded-md bg-slate-800 hover:bg-slate-700 border border-slate-700 text-xs text-slate-200 font-medium"
              >
                {f.label}
              </a>
            ))}
          </div>
        )}
      </div>

      <div className="space-y-3">
        {filtered.length === 0 ? (
          <div className="bg-[#111827] border border-slate-800 rounded-xl p-10 text-center text-sm text-slate-400">
            No defects match the current filters (0 false positives on clean runs).
          </div>
        ) : (
          filtered.map((d) => {
            const open = expandedId === d.defect_id;
            return (
              <div key={d.defect_id} className="bg-[#111827] border border-slate-800 rounded-xl overflow-hidden">
                <div
                  onClick={() => setExpandedId(open ? null : d.defect_id)}
                  className="px-5 py-3.5 cursor-pointer hover:bg-slate-800/40 flex flex-wrap items-center justify-between gap-3"
                >
                  <div className="flex items-center gap-2.5 flex-wrap">
                    <SeverityBadge severity={d.severity} />
                    <StatusPill status={d.classification} />
                    <span className="font-mono text-xs text-sky-300">{d.defect_id}</span>
                    <span className="text-sm font-medium text-slate-100">{d.title}</span>
                  </div>
                  <div className="flex items-center gap-2 text-xs">
                    <MethodBadge method={d.method} />
                    <code className="text-slate-300">{d.endpoint}</code>
                    <span className="text-slate-500">Conf: {d.confidence}</span>
                  </div>
                </div>

                {open && (
                  <div className="px-5 pb-5 pt-3 border-t border-slate-800/80 space-y-4 text-xs">
                    <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                      <div className="bg-slate-900/70 border border-slate-800 rounded-lg p-3">
                        <div className="text-slate-400 uppercase text-[11px] mb-1">Expected Result</div>
                        <div className="text-emerald-300">{d.expected_result}</div>
                      </div>
                      <div className="bg-slate-900/70 border border-slate-800 rounded-lg p-3">
                        <div className="text-slate-400 uppercase text-[11px] mb-1">Actual Result</div>
                        <div className="text-rose-300">{d.actual_result}</div>
                      </div>
                    </div>

                    <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                      <div>
                        <div className="text-slate-400 uppercase text-[11px] mb-1">Business Impact</div>
                        <p className="text-slate-200 leading-relaxed">{d.business_impact}</p>
                      </div>
                      <div>
                        <div className="text-slate-400 uppercase text-[11px] mb-1">Suggested Investigation</div>
                        <p className="text-slate-200 leading-relaxed">{d.suggested_investigation}</p>
                      </div>
                    </div>

                    <div className="flex flex-wrap items-center justify-between gap-3 bg-slate-900/50 border border-slate-800 rounded-lg px-3 py-2">
                      <div className="flex flex-wrap gap-4 text-slate-400">
                        <span>Repro: <strong className="text-slate-200">{d.reproduction_status}</strong></span>
                        <span>OTel Trace: <code className="text-sky-300">{d.trace_id || "N/A"}</code></span>
                        {d.owasp_category && <span>OWASP: <strong className="text-amber-300">{d.owasp_category}</strong></span>}
                        <span>Occurrences: <strong className="text-slate-200">{d.occurrences}</strong></span>
                      </div>
                      <div className="flex items-center gap-2">
                        <span className="text-slate-400">Retest Status:</span>
                        <select
                          value={d.retest_status}
                          onClick={(e) => e.stopPropagation()}
                          onChange={(e) => handleRetestChange(d.defect_id, e.target.value)}
                          className="bg-slate-950 border border-slate-700 rounded px-2 py-1 text-slate-100"
                        >
                          <option value="open">Open</option>
                          <option value="in_progress">In Progress</option>
                          <option value="fixed">Fixed</option>
                          <option value="verified">Verified</option>
                          <option value="wont_fix">Won&apos;t Fix</option>
                        </select>
                      </div>
                    </div>

                    <div>
                      <div className="text-slate-400 uppercase text-[11px] mb-1">Reproduction Steps</div>
                      <ol className="list-decimal list-inside space-y-1 text-slate-200">
                        {d.reproduction_steps.map((step, idx) => (
                          <li key={idx}>{step}</li>
                        ))}
                      </ol>
                    </div>

                    <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                      <div>
                        <div className="text-slate-400 uppercase text-[11px] mb-1">Sanitized Request Evidence</div>
                        <pre className="bg-slate-950 border border-slate-800 rounded-lg p-3 overflow-auto max-h-48 text-[11px] text-sky-200">
                          {JSON.stringify(d.sanitized_request, null, 2)}
                        </pre>
                      </div>
                      <div>
                        <div className="text-slate-400 uppercase text-[11px] mb-1">Sanitized Response Evidence</div>
                        <pre className="bg-slate-950 border border-slate-800 rounded-lg p-3 overflow-auto max-h-48 text-[11px] text-amber-200">
                          {JSON.stringify(d.sanitized_response, null, 2)}
                        </pre>
                      </div>
                    </div>
                  </div>
                )}
              </div>
            );
          })
        )}
      </div>
    </div>
  );
}
