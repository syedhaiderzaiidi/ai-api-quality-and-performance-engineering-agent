"use client";

import React from "react";

export function MethodBadge({ method }: { method: string }) {
  const m = method.toUpperCase();
  const cls =
    m === "GET"
      ? "bg-emerald-500/15 text-emerald-300 border-emerald-500/30"
      : m === "POST"
      ? "bg-sky-500/15 text-sky-300 border-sky-500/30"
      : m === "PATCH" || m === "PUT"
      ? "bg-amber-500/15 text-amber-300 border-amber-500/30"
      : m === "DELETE"
      ? "bg-rose-500/15 text-rose-300 border-rose-500/30"
      : "bg-slate-700/50 text-slate-300 border-slate-600";
  return (
    <span className={`inline-flex items-center px-2 py-0.5 rounded text-[11px] font-mono font-semibold border ${cls}`}>
      {m}
    </span>
  );
}

export function SeverityBadge({ severity }: { severity: string }) {
  const s = severity.toLowerCase();
  const cls =
    s === "critical"
      ? "bg-rose-500/20 text-rose-300 border-rose-500/40"
      : s === "high"
      ? "bg-orange-500/20 text-orange-300 border-orange-500/40"
      : s === "medium"
      ? "bg-amber-500/20 text-amber-300 border-amber-500/40"
      : "bg-blue-500/20 text-blue-300 border-blue-500/40";
  return (
    <span className={`inline-flex items-center px-2 py-0.5 rounded-full text-[11px] font-semibold uppercase tracking-wide border ${cls}`}>
      {s}
    </span>
  );
}

export function StatusPill({ status }: { status: string }) {
  const s = status.toLowerCase();
  const cls =
    s === "completed" || s === "passed" || s === "pass" || s === "confirmed" || s === "verified"
      ? "bg-emerald-500/15 text-emerald-300 border-emerald-500/30"
      : s === "running" || s === "in_progress"
      ? "bg-sky-500/15 text-sky-300 border-sky-500/30"
      : s === "failed" || s === "fail" || s === "stopped"
      ? "bg-rose-500/15 text-rose-300 border-rose-500/30"
      : "bg-amber-500/15 text-amber-300 border-amber-500/30";
  return (
    <span className={`inline-flex items-center px-2.5 py-0.5 rounded-full text-[11px] font-medium border ${cls}`}>
      {status}
    </span>
  );
}

export function KpiCard({
  label,
  value,
  sub,
  accent = "text-slate-100",
  icon,
}: {
  label: string;
  value: string | number;
  sub?: string;
  accent?: string;
  icon?: React.ReactNode;
}) {
  return (
    <div className="bg-[#111827] border border-slate-800/90 rounded-xl p-4 flex flex-col justify-between hover:border-slate-700 transition-colors">
      <div className="flex items-center justify-between text-slate-400 text-xs font-medium uppercase tracking-wider">
        <span>{label}</span>
        {icon}
      </div>
      <div className={`text-2xl font-bold mt-2 tracking-tight ${accent}`}>{value}</div>
      {sub && <div className="text-xs text-slate-400 mt-1">{sub}</div>}
    </div>
  );
}
