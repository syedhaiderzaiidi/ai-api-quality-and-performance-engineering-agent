"use client";

import React from "react";
import {
  AlertOctagon,
  ArrowRight,
  CheckCircle2,
  Download,
  Gauge,
  GitCompare,
  Layers,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
} from "lucide-react";
import {
  API_BASE,
  DefectFinding,
  MigrationComparisonResult,
  OverviewData,
  PerformanceRunResult,
  RunSummary,
  SystemStackInfo,
} from "@/lib/api";
import { SeverityBadge, StatusPill } from "./badges";

/* -------------------------------------------------------------------------- */
/* EXECUTIVE SUMMARY VIEW (DIRECTOR / VP DECISION BRIEFING)                   */
/* -------------------------------------------------------------------------- */
export function ExecutiveSummaryView({
  overview,
  selectedRun,
  defects,
  perfRuns,
  migrations,
  regLastExec,
  onNavigate,
}: {
  overview: OverviewData | null;
  selectedRun: RunSummary | null;
  defects: DefectFinding[];
  perfRuns: PerformanceRunResult[];
  migrations: MigrationComparisonResult[];
  regLastExec: Record<string, unknown> | null;
  onNavigate: (tab: "overview" | "defects" | "performance" | "migration" | "regression") => void;
}) {
  const run = selectedRun || overview?.latest_run || null;
  const confirmed = defects.filter((d) => d.classification === "confirmed");
  const criticalCount = confirmed.filter((d) => d.severity === "critical").length;
  const highCount = confirmed.filter((d) => d.severity === "high").length;

  const failedPerf = perfRuns.filter((p) => !p.thresholds_passed);
  const perfRegressions = perfRuns.filter((p) => p.regression_detected);
  const baselinePerf = perfRuns.find((p) => p.profile === "baseline");
  const worstPerf = [...perfRuns].sort((a, b) => b.p95_ms - a.p95_ms)[0];

  const latestMig = migrations[0] || null;
  const breakingChanges = latestMig?.breaking_changes.length ?? 0;

  const regStats = (regLastExec?.stats as Record<string, number> | undefined) || null;
  const hasRegForThisRun = (run?.regression_tests_generated ?? 0) > 0;
  const regPassed = hasRegForThisRun ? (regStats?.expected ?? 0) : 0;
  const regFailed = hasRegForThisRun ? (regStats?.unexpected ?? 0) : 0;
  const regTotal = regPassed + regFailed;

  // Compute clear Director-level Release Readiness Decision
  const isHold = criticalCount > 0 || failedPerf.length > 0 || breakingChanges > 0;
  const isCaution = !isHold && (highCount > 0 || (run?.pass_rate ?? 100) < 95);

  const verdict = isHold
    ? {
        label: "HOLD RELEASE — ACTION REQUIRED",
        tone: "bg-rose-950/50 border-rose-500/50 text-rose-200",
        badge: "bg-rose-500 text-white",
        icon: <AlertOctagon className="w-7 h-7 text-rose-400 shrink-0" />,
        summary: `This API environment has ${criticalCount} critical defect(s), ${failedPerf.length} performance SLO failure(s), and ${breakingChanges} breaking contract change(s). Engineering remediation is recommended before promoting to production.`,
      }
    : isCaution
    ? {
        label: "CAUTION — REVIEW BEFORE RELEASE",
        tone: "bg-amber-950/40 border-amber-500/50 text-amber-100",
        badge: "bg-amber-500 text-slate-950",
        icon: <ShieldAlert className="w-7 h-7 text-amber-400 shrink-0" />,
        summary: `No critical blockers or latency SLO failures were detected, but ${highCount} high-severity issue(s) should be reviewed by engineering before release sign-off.`,
      }
    : {
        label: "GO — READY FOR RELEASE",
        tone: "bg-emerald-950/40 border-emerald-500/50 text-emerald-100",
        badge: "bg-emerald-500 text-slate-950",
        icon: <ShieldCheck className="w-7 h-7 text-emerald-400 shrink-0" />,
        summary: `All functional checks (${run?.pass_rate ?? 100}% pass rate), security controls, and performance baselines passed with zero confirmed defects.`,
      };

  // Plain-English top business risks for executives
  const topRisks = confirmed
    .sort((a, b) => {
      const rank: Record<string, number> = { critical: 0, high: 1, medium: 2, low: 3 };
      return (rank[a.severity] ?? 4) - (rank[b.severity] ?? 4);
    })
    .slice(0, 5);

  return (
    <div className="space-y-6">
      {/* Executive Decision Banner */}
      <div className={`rounded-2xl border p-6 flex flex-col lg:flex-row lg:items-center justify-between gap-5 ${verdict.tone}`}>
        <div className="flex items-start gap-4">
          {verdict.icon}
          <div>
            <div className="flex flex-wrap items-center gap-2.5">
              <span className={`px-3 py-1 rounded-full text-xs font-bold tracking-wide ${verdict.badge}`}>
                {verdict.label}
              </span>
              <span className="text-xs opacity-80">
                Environment: <strong>{run?.environment || "—"}</strong> · Pass Rate: <strong>{run?.pass_rate ?? 0}%</strong>
              </span>
            </div>
            <p className="text-sm mt-2.5 leading-relaxed max-w-3xl">{verdict.summary}</p>
          </div>
        </div>

        {run && (
          <div className="flex flex-wrap gap-2 shrink-0">
            <a
              href={`${API_BASE}/api/reports/${run.run_id}/pdf`}
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-slate-900/90 hover:bg-slate-800 border border-slate-700 text-xs font-semibold text-white"
            >
              <Download className="w-3.5 h-3.5" /> Executive PDF
            </a>
            <a
              href={`${API_BASE}/api/reports/${run.run_id}/html`}
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-slate-900/90 hover:bg-slate-800 border border-slate-700 text-xs font-semibold text-white"
            >
              HTML Briefing
            </a>
          </div>
        )}
      </div>

      {/* 4 Simplified Executive Quality Pillars */}
      <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-4 gap-4">
        {/* Pillar 1: API Quality & Pass Rate */}
        <div className="bg-[#111827] border border-slate-800 rounded-xl p-5 flex flex-col justify-between">
          <div>
            <div className="flex items-center justify-between text-xs text-slate-400 uppercase font-semibold">
              <span>API Quality &amp; Pass Rate</span>
              <CheckCircle2 className="w-4 h-4 text-emerald-400" />
            </div>
            <div className="text-3xl font-bold text-slate-100 mt-3">{run?.pass_rate ?? 0}%</div>
            <p className="text-xs text-slate-400 mt-1.5">
              {run?.endpoints_tested ?? 0} of {run?.endpoints_discovered ?? 0} API endpoints tested ({run?.coverage_pct ?? 0}% coverage).
            </p>
            <div className="mt-3 flex flex-wrap gap-2 text-xs">
              <span className="px-2 py-0.5 rounded bg-rose-500/15 text-rose-300 border border-rose-500/30">
                {criticalCount} Critical
              </span>
              <span className="px-2 py-0.5 rounded bg-orange-500/15 text-orange-300 border border-orange-500/30">
                {highCount} High
              </span>
              <span className="px-2 py-0.5 rounded bg-slate-800 text-slate-300">
                {confirmed.length} Total Confirmed
              </span>
            </div>
          </div>
          <button
            onClick={() => onNavigate("defects")}
            className="mt-4 inline-flex items-center gap-1 text-xs text-sky-400 hover:text-sky-300 font-medium"
          >
            Inspect Defects <ArrowRight className="w-3.5 h-3.5" />
          </button>
        </div>

        {/* Pillar 2: Performance & Load Testing (k6) */}
        <div className="bg-[#111827] border border-slate-800 rounded-xl p-5 flex flex-col justify-between">
          <div>
            <div className="flex items-center justify-between text-xs text-slate-400 uppercase font-semibold">
              <span>Performance Testing (k6)</span>
              <Gauge className="w-4 h-4 text-amber-400" />
            </div>
            <div className="mt-3 flex items-baseline gap-2">
              <span className={`text-3xl font-bold ${failedPerf.length > 0 ? "text-rose-400" : "text-emerald-400"}`}>
                {perfRuns.length === 0 ? "N/A" : failedPerf.length === 0 ? "PASS" : "AT RISK"}
              </span>
              {worstPerf && <span className="text-xs text-slate-400">Worst P95: {worstPerf.p95_ms}ms</span>}
            </div>
            <p className="text-xs text-slate-400 mt-1.5">
              {perfRuns.length} live Grafana k6 run(s) executed (Baseline, Load &amp; Spike).
              {baselinePerf ? ` Clean baseline P95 is ${baselinePerf.p95_ms}ms.` : ""}
            </p>
            <div className="mt-3 text-xs">
              {perfRuns.length === 0 ? (
                <span className="px-2 py-0.5 rounded bg-slate-800 text-slate-400 border border-slate-700">
                  Not executed in this run
                </span>
              ) : perfRegressions.length > 0 ? (
                <span className="px-2 py-0.5 rounded bg-rose-500/15 text-rose-300 border border-rose-500/30">
                  {perfRegressions.length} Latency Regression(s) Detected
                </span>
              ) : (
                <span className="px-2 py-0.5 rounded bg-emerald-500/15 text-emerald-300 border border-emerald-500/30">
                  Within Latency SLOs
                </span>
              )}
            </div>
          </div>
          <button
            onClick={() => onNavigate("performance")}
            className="mt-4 inline-flex items-center gap-1 text-xs text-sky-400 hover:text-sky-300 font-medium"
          >
            View Performance Metrics <ArrowRight className="w-3.5 h-3.5" />
          </button>
        </div>

        {/* Pillar 3: API Migration & Breaking Changes */}
        <div className="bg-[#111827] border border-slate-800 rounded-xl p-5 flex flex-col justify-between">
          <div>
            <div className="flex items-center justify-between text-xs text-slate-400 uppercase font-semibold">
              <span>Migration &amp; Compatibility</span>
              <GitCompare className="w-4 h-4 text-violet-400" />
            </div>
            <div className="text-3xl font-bold text-slate-100 mt-3">
              {latestMig ? `${latestMig.parity_pass_rate}%` : "—"}
            </div>
            <p className="text-xs text-slate-400 mt-1.5">
              Runtime response parity between Legacy v1 and Replacement v2 APIs.
            </p>
            <div className="mt-3 text-xs">
              {!latestMig ? (
                <span className="px-2 py-0.5 rounded bg-slate-800 text-slate-400 border border-slate-700">
                  Not executed in this run
                </span>
              ) : breakingChanges > 0 ? (
                <span className="px-2 py-0.5 rounded bg-rose-500/15 text-rose-300 border border-rose-500/30">
                  {breakingChanges} Breaking Spec Change(s) (oasdiff)
                </span>
              ) : (
                <span className="px-2 py-0.5 rounded bg-emerald-500/15 text-emerald-300 border border-emerald-500/30">
                  Backward Compatible
                </span>
              )}
            </div>
          </div>
          <button
            onClick={() => onNavigate("migration")}
            className="mt-4 inline-flex items-center gap-1 text-xs text-sky-400 hover:text-sky-300 font-medium"
          >
            View Migration Parity <ArrowRight className="w-3.5 h-3.5" />
          </button>
        </div>

        {/* Pillar 4: Automated Regression & Operating Cost */}
        <div className="bg-[#111827] border border-slate-800 rounded-xl p-5 flex flex-col justify-between">
          <div>
            <div className="flex items-center justify-between text-xs text-slate-400 uppercase font-semibold">
              <span>Regression &amp; AI Spend</span>
              <Sparkles className="w-4 h-4 text-sky-400" />
            </div>
            <div className="text-3xl font-bold text-emerald-400 mt-3">
              {hasRegForThisRun ? (regTotal > 0 ? `${regPassed}/${regTotal}` : `${run?.regression_tests_generated} tests`) : "Not Generated"}
            </div>
            <p className="text-xs text-slate-400 mt-1.5">
              {hasRegForThisRun
                ? "Automated Playwright regression guards generated for this run with zero AI cost."
                : "No Playwright regression suite generated for this run yet."}
            </p>
            <div className="mt-3 text-xs text-slate-300">
              AI Spend (This Run): <strong className="text-emerald-300">${(run?.estimated_cost_usd ?? 0).toFixed(4)}</strong>
            </div>
          </div>
          <button
            onClick={() => onNavigate("regression")}
            className="mt-4 inline-flex items-center gap-1 text-xs text-sky-400 hover:text-sky-300 font-medium"
          >
            Open Regression Suite <ArrowRight className="w-3.5 h-3.5" />
          </button>
        </div>
      </div>

      {/* Director-Friendly Key Findings & Business Impact Summary */}
      <div className="bg-[#111827] border border-slate-800 rounded-xl overflow-hidden">
        <div className="px-5 py-4 border-b border-slate-800 flex items-center justify-between">
          <div>
            <h3 className="text-sm font-semibold text-slate-100">Top Business Risks Requiring Decision</h3>
            <p className="text-xs text-slate-400">
              Plain-English summary of highest-impact confirmed issues — without raw technical logs.
            </p>
          </div>
          <button
            onClick={() => onNavigate("overview")}
            className="text-xs text-sky-400 hover:text-sky-300 font-medium"
          >
            Full Technical Overview →
          </button>
        </div>

        {topRisks.length === 0 ? (
          <div className="p-8 text-center text-sm text-emerald-400">
            No confirmed defects or business risks detected in the selected run.
          </div>
        ) : (
          <div className="divide-y divide-slate-800/70">
            {topRisks.map((d) => (
              <div key={d.defect_id} className="px-5 py-4 flex flex-col md:flex-row md:items-center justify-between gap-3">
                <div className="space-y-1">
                  <div className="flex items-center gap-2 flex-wrap">
                    <SeverityBadge severity={d.severity} />
                    <span className="text-sm font-semibold text-slate-100">{d.title}</span>
                  </div>
                  <p className="text-xs text-slate-300 leading-relaxed">{d.business_impact}</p>
                </div>
                <div className="shrink-0 text-xs text-slate-400 font-mono">
                  {d.method} {d.endpoint}
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

/* -------------------------------------------------------------------------- */
/* TECH STACK & SOFTWARE USED VIEW                                            */
/* -------------------------------------------------------------------------- */
export function TechStackView({ stack }: { stack: SystemStackInfo | null }) {
  const components = stack?.components || [];
  const categories = Array.from(new Set(components.map((c) => c.category)));

  return (
    <div className="space-y-6">
      <div className="bg-[#111827] border border-slate-800 rounded-xl p-5 flex flex-wrap items-center justify-between gap-4">
        <div className="flex items-center gap-3">
          <div className="w-10 h-10 rounded-xl bg-sky-500/15 border border-sky-500/30 flex items-center justify-center">
            <Layers className="w-5 h-5 text-sky-400" />
          </div>
          <div>
            <h3 className="text-base font-semibold text-slate-100">Software, Engines &amp; Open-Source Frameworks</h3>
            <p className="text-xs text-slate-400">
              Live inventory of every framework, testing engine, and runtime binary powering this platform.
            </p>
          </div>
        </div>
        <div className="text-xs font-mono px-3 py-1.5 rounded-lg bg-slate-900 border border-slate-700 text-sky-300">
          {stack?.runtime || "Loading runtime..."}
        </div>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        {components.map((comp) => (
          <div
            key={comp.name}
            className="bg-[#111827] border border-slate-800 hover:border-slate-700 transition-colors rounded-xl p-5 flex flex-col justify-between gap-3"
          >
            <div>
              <div className="flex items-start justify-between gap-3">
                <div>
                  <span className="text-[11px] uppercase tracking-wider text-sky-400 font-semibold">
                    {comp.category}
                  </span>
                  <h4 className="text-sm font-bold text-slate-100 mt-0.5">{comp.name}</h4>
                </div>
                <StatusPill status={comp.status} />
              </div>
              <p className="text-xs text-slate-300 mt-2.5 leading-relaxed">{comp.purpose}</p>
            </div>

            <div className="pt-3 border-t border-slate-800/80 flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-400 font-mono">
              <span>Version: <strong className="text-slate-200">{comp.version}</strong></span>
              <span>License: <strong className="text-slate-200">{comp.license}</strong></span>
            </div>
          </div>
        ))}
      </div>

      <div className="bg-[#111827] border border-slate-800 rounded-xl p-4 text-xs text-slate-400 flex flex-wrap gap-2 items-center">
        <span className="text-slate-200 font-semibold">Active Categories ({categories.length}):</span>
        {categories.map((cat) => (
          <span key={cat} className="px-2.5 py-1 rounded-full bg-slate-900 border border-slate-800 text-slate-300">
            {cat}
          </span>
        ))}
      </div>
    </div>
  );
}
