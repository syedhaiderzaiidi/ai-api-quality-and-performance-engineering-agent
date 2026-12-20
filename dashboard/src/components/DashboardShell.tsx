"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  Activity,
  BarChart3,
  Briefcase,
  Bug,
  Compass,
  FileCode2,
  Gauge,
  GitCompare,
  Layers,
  LayoutDashboard,
  RefreshCw,
  ShieldCheck,
} from "lucide-react";
import {
  DefectFinding,
  EndpointSpec,
  EvaluationScorecard,
  HttpExecutionRecord,
  MigrationComparisonResult,
  OverviewData,
  PerformanceRunResult,
  RunSummary,
  SystemStackInfo,
  apiFetch,
} from "@/lib/api";
import { ApiExplorerView, DefectCenterView, LiveExecutionView, OverviewView } from "./ViewsCore";
import { BenchmarkingView, MigrationView, PerformanceView, RegressionSuiteView } from "./ViewsEngineering";
import { ExecutiveSummaryView, TechStackView } from "./ViewsExecutive";

type TabId =
  | "executive"
  | "overview"
  | "live"
  | "explorer"
  | "defects"
  | "regression"
  | "performance"
  | "migration"
  | "benchmarks"
  | "stack";

const NAV_ITEMS: Array<{ id: TabId; label: string; icon: React.ComponentType<{ className?: string }> }> = [
  { id: "executive", label: "Executive Summary", icon: Briefcase },
  { id: "overview", label: "Overview", icon: LayoutDashboard },
  { id: "live", label: "Live Execution", icon: Activity },
  { id: "explorer", label: "API Explorer", icon: Compass },
  { id: "defects", label: "Defect Center", icon: Bug },
  { id: "regression", label: "Regression Suite", icon: FileCode2 },
  { id: "performance", label: "Performance (k6)", icon: Gauge },
  { id: "migration", label: "Migration (oasdiff)", icon: GitCompare },
  { id: "benchmarks", label: "AI Benchmarking", icon: BarChart3 },
];

const PLATFORM_ITEMS: Array<{ id: TabId; label: string; icon: React.ComponentType<{ className?: string }> }> = [
  { id: "stack", label: "Tech Stack & Tools", icon: Layers },
];

export default function DashboardShell() {
  const [tab, setTab] = useState<TabId>("executive");
  const [overview, setOverview] = useState<OverviewData | null>(null);
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null);
  const [selectedRun, setSelectedRun] = useState<RunSummary | null>(null);
  const [endpoints, setEndpoints] = useState<EndpointSpec[]>([]);
  const [executions, setExecutions] = useState<HttpExecutionRecord[]>([]);
  const [defects, setDefects] = useState<DefectFinding[]>([]);
  const [perfRuns, setPerfRuns] = useState<PerformanceRunResult[]>([]);
  const [migrations, setMigrations] = useState<MigrationComparisonResult[]>([]);
  const [benchmarks, setBenchmarks] = useState<EvaluationScorecard[]>([]);
  const [regFiles, setRegFiles] = useState<Array<{ path: string; content: string }>>([]);
  const [regLastExec, setRegLastExec] = useState<Record<string, unknown> | null>(null);
  const [stackInfo, setStackInfo] = useState<SystemStackInfo | null>(null);
  const [isolatedMode, setIsolatedMode] = useState(false);
  const [showHistory, setShowHistory] = useState(false);
  const [loading, setLoading] = useState(true);
  const [connError, setConnError] = useState<string | null>(null);

  const loadRunDetails = useCallback(async (runId: string) => {
    try {
      const [detail, runPerf, runMig] = await Promise.all([
        apiFetch<{
          summary: RunSummary;
          endpoints: EndpointSpec[];
          executions: HttpExecutionRecord[];
          defects: DefectFinding[];
        }>(`/api/runs/${runId}`),
        apiFetch<PerformanceRunResult[]>(`/api/performance?run_id=${encodeURIComponent(runId)}`),
        apiFetch<MigrationComparisonResult[]>(`/api/migration?run_id=${encodeURIComponent(runId)}`),
      ]);
      setSelectedRun(detail.summary);
      setEndpoints(detail.endpoints);
      setExecutions(detail.executions);
      setDefects(detail.defects);
      // Scope performance & migration tabs to this run when it has its own data (fresh per-run view)
      setPerfRuns(runPerf);
      setMigrations(runMig);
    } catch (e) {
      setConnError(String(e));
    }
  }, []);

  const refreshAll = useCallback(async () => {
    setLoading(true);
    setConnError(null);
    try {
      const params = typeof window !== "undefined" ? new URLSearchParams(window.location.search) : null;
      const urlRunId = params?.get("run_id") || null;
      setIsolatedMode(params?.get("isolated") === "1");
      const [ov, evals, reg, stk] = await Promise.all([
        apiFetch<OverviewData>("/api/overview"),
        apiFetch<EvaluationScorecard[]>("/api/benchmarks"),
        apiFetch<{ files: Array<{ path: string; content: string }>; last_execution: Record<string, unknown> | null }>(
          "/api/regression/files"
        ),
        apiFetch<SystemStackInfo>("/api/system/stack"),
      ]);
      setOverview(ov);
      setBenchmarks(evals);
      setRegFiles(reg.files || []);
      setRegLastExec(reg.last_execution || null);
      setStackInfo(stk);

      const defaultRun = urlRunId || selectedRunId || ov.latest_run?.run_id || null;
      if (defaultRun) {
        setSelectedRunId(defaultRun);
        await loadRunDetails(defaultRun);
      }
    } catch (e) {
      setConnError(String(e));
    } finally {
      setLoading(false);
    }
  }, [loadRunDetails, selectedRunId]);

  useEffect(() => {
    refreshAll();
  }, [refreshAll]);

  const handleSelectRun = async (runId: string) => {
    setSelectedRunId(runId);
    if (typeof window !== "undefined") {
      const nextUrl = new URL(window.location.href);
      nextUrl.searchParams.set("run_id", runId);
      window.history.replaceState({}, "", nextUrl.toString());
    }
    await loadRunDetails(runId);
  };

  return (
    <div className="min-h-screen flex flex-col md:flex-row bg-[#0b0f19] text-slate-100">
      {/* Sidebar Navigation */}
      <aside className="w-full md:w-64 bg-[#0d1322] border-b md:border-b-0 md:border-r border-slate-800/90 flex flex-col shrink-0">
        <div className="px-5 py-5 border-b border-slate-800/80 flex items-center gap-3">
          <div className="w-9 h-9 rounded-lg bg-sky-500/15 border border-sky-500/40 flex items-center justify-center">
            <ShieldCheck className="w-5 h-5 text-sky-400" />
          </div>
          <div>
            <div className="text-sm font-bold tracking-tight text-slate-100 leading-tight">Syed&apos;s API Quality &amp; Perf Agent</div>
            <div className="text-[11px] text-slate-400">Autonomous AI Engineering</div>
          </div>
        </div>

        <nav className="p-3 flex md:flex-col gap-1 overflow-x-auto" aria-label="Dashboard sections">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            const active = tab === item.id;
            return (
              <button
                key={item.id}
                onClick={() => setTab(item.id)}
                aria-current={active ? "page" : undefined}
                className={`flex items-center gap-2.5 px-3 py-2.5 rounded-lg text-xs font-medium whitespace-nowrap transition-colors ${
                  active
                    ? "bg-sky-500/15 text-sky-300 border border-sky-500/30"
                    : "text-slate-400 hover:text-slate-100 hover:bg-slate-800/50 border border-transparent"
                }`}
              >
                <Icon className="w-4 h-4 shrink-0" />
                <span>{item.label}</span>
                {item.id === "defects" && defects.length > 0 && (
                  <span className="ml-auto px-1.5 py-0.5 text-[10px] rounded-full bg-rose-500/20 text-rose-300 font-semibold">
                    {defects.length}
                  </span>
                )}
              </button>
            );
          })}
        </nav>

        <div className="mt-auto border-t border-slate-800/80 p-3 space-y-3">
          <div>
            <div className="px-3 pb-1.5 text-[10px] font-semibold uppercase tracking-widest text-slate-500">
              Platform
            </div>
            {PLATFORM_ITEMS.map((item) => {
              const Icon = item.icon;
              const active = tab === item.id;
              return (
                <button
                  key={item.id}
                  onClick={() => setTab(item.id)}
                  aria-current={active ? "page" : undefined}
                  className={`w-full flex items-center gap-2.5 px-3 py-2 rounded-lg text-xs font-medium whitespace-nowrap transition-colors ${
                    active
                      ? "bg-sky-500/15 text-sky-300 border border-sky-500/30"
                      : "text-slate-400 hover:text-slate-100 hover:bg-slate-800/50 border border-transparent"
                  }`}
                >
                  <Icon className="w-4 h-4 shrink-0" />
                  <span>{item.label}</span>
                </button>
              );
            })}
          </div>
          <div className="px-3 pt-2 border-t border-slate-800/60 hidden md:block text-[11px] text-slate-500 space-y-1">
            <div className="flex items-center gap-1.5 text-emerald-400">
              <span className="w-2 h-2 rounded-full bg-emerald-400 animate-pulse" />
              Live SQLite Control Plane
            </div>
          </div>
        </div>
      </aside>

      {/* Main Content */}
      <main className="flex-1 min-w-0 flex flex-col">
        <header className="px-6 py-4 border-b border-slate-800/80 bg-[#0d1322]/70 backdrop-blur flex flex-wrap items-center justify-between gap-4">
          <div>
            <h1 className="text-lg font-semibold text-slate-100">
              {[...NAV_ITEMS, ...PLATFORM_ITEMS].find((n) => n.id === tab)?.label}
            </h1>
            <p className="text-xs text-slate-400">
              {selectedRun
                ? `Inspecting ${selectedRun.run_id} (${selectedRun.environment}) · ${selectedRun.target_base_url}`
                : "Real-time API testing, security, performance, and migration telemetry"}
            </p>
          </div>

          <div className="flex items-center gap-3">
            {!isolatedMode && overview && overview.recent_runs.length > 1 && (
              <button
                onClick={() => setShowHistory((v) => !v)}
                className={`px-2.5 py-1.5 rounded-lg border text-xs font-medium transition-colors ${
                  showHistory
                    ? "bg-sky-500/20 border-sky-500/40 text-sky-300"
                    : "bg-slate-900 border-slate-700 text-slate-300 hover:bg-slate-800"
                }`}
              >
                {showHistory ? "Showing History" : `History (${overview.recent_runs.length})`}
              </button>
            )}
            {!isolatedMode && showHistory && overview && overview.recent_runs.length > 0 && (
              <select
                aria-label="Select execution run"
                value={selectedRunId || ""}
                onChange={(e) => handleSelectRun(e.target.value)}
                className="bg-slate-900 border border-slate-700 rounded-lg px-3 py-1.5 text-xs text-slate-200 font-mono"
              >
                {overview.recent_runs.map((r) => (
                  <option key={r.run_id} value={r.run_id}>
                    {r.run_id} — {r.environment} ({r.confirmed_defects} defects)
                  </option>
                ))}
              </select>
            )}
            {(!showHistory || isolatedMode) && selectedRunId && (
              <span className="px-2.5 py-1.5 rounded-lg bg-sky-500/15 border border-sky-500/30 text-xs font-mono text-sky-300">
                Latest Run: {selectedRunId}
              </span>
            )}
            <button
              onClick={refreshAll}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 border border-slate-700 text-xs text-slate-200"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${loading ? "animate-spin" : ""}`} /> Refresh
            </button>
          </div>
        </header>

        <div className="p-6 flex-1">
          {connError && (
            <div className="mb-4 p-3 rounded-lg bg-rose-950/50 border border-rose-800 text-xs text-rose-300">
              Control Plane connection error: {connError}. Ensure FastAPI server is running on port 8100.
            </div>
          )}

          {tab === "executive" && (
            <ExecutiveSummaryView
              overview={overview}
              selectedRun={selectedRun}
              defects={defects}
              perfRuns={perfRuns}
              migrations={migrations}
              regLastExec={regLastExec}
              onNavigate={(target) => setTab(target)}
            />
          )}
          {tab === "overview" && (
            <OverviewView
              overview={overview}
              defects={defects}
              selectedRun={selectedRun}
              perfCount={perfRuns.length}
              migrationCount={migrations.length}
              showHistory={showHistory && !isolatedMode}
              onSelectRun={handleSelectRun}
              onJumpToDefects={() => setTab("defects")}
            />
          )}
          {tab === "live" && (
            <LiveExecutionView
              onRunFinished={(rid) => {
                setSelectedRunId(rid);
                refreshAll();
              }}
            />
          )}
          {tab === "explorer" && <ApiExplorerView endpoints={endpoints} executions={executions} />}
          {tab === "defects" && (
            <DefectCenterView
              runId={selectedRunId}
              defects={defects}
              onRetestUpdated={() => selectedRunId && loadRunDetails(selectedRunId)}
            />
          )}
          {tab === "regression" && <RegressionSuiteView files={regFiles} lastExecution={regLastExec} />}
          {tab === "performance" && <PerformanceView runs={perfRuns} />}
          {tab === "migration" && <MigrationView comparisons={migrations} />}
          {tab === "benchmarks" && <BenchmarkingView evaluations={benchmarks} />}
          {tab === "stack" && <TechStackView stack={stackInfo} />}
        </div>
      </main>
    </div>
  );
}
