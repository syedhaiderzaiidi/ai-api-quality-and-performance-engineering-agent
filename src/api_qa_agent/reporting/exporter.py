"""Canonical multi-format report exporter: HTML, PDF, JSON, CSV, Markdown, and Jira-compatible format."""

from __future__ import annotations

import csv
import html
import io
import json
from typing import Any

from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from api_qa_agent.core.models import (
    DefectFinding,
    MigrationComparisonResult,
    PerformanceRunResult,
    RunSummary,
)
from api_qa_agent.core.policy import SecretRedactor

JIRA_PRIORITY_MAP = {
    "critical": "Highest",
    "high": "High",
    "medium": "Medium",
    "low": "Low",
}


class ReportExporter:
    """Exports sanitized, engineering-ready reports in HTML, PDF, JSON, CSV, Markdown, and Jira formats."""

    def __init__(self, redactor: SecretRedactor | None = None) -> None:
        self.redactor = redactor or SecretRedactor()

    def _sanitize_defects(self, defects: list[DefectFinding]) -> list[dict[str, Any]]:
        return [self.redactor.redact_data(d.model_dump(mode="json")) for d in defects]

    def export_json(
        self,
        summary: RunSummary,
        defects: list[DefectFinding],
        performance: list[PerformanceRunResult] | None = None,
        migration: list[MigrationComparisonResult] | None = None,
    ) -> str:
        payload = {
            "report_type": "ai_api_quality_and_performance_report",
            "run_summary": summary.model_dump(mode="json"),
            "defects": self._sanitize_defects(defects),
            "performance_runs": [p.model_dump(mode="json") for p in (performance or [])],
            "migration_comparisons": [m.model_dump(mode="json") for m in (migration or [])],
        }
        return json.dumps(payload, indent=2)

    def export_csv(self, defects: list[DefectFinding]) -> str:
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow([
            "Defect ID",
            "Title",
            "Severity",
            "Confidence",
            "Classification",
            "Method",
            "Endpoint",
            "Environment",
            "OWASP Category",
            "Expected Result",
            "Actual Result",
            "Business Impact",
            "Reproduction Status",
            "Retest Status",
            "Trace ID",
            "Generated Test",
        ])
        for d in self._sanitize_defects(defects):
            writer.writerow([
                d["defect_id"],
                d["title"],
                d["severity"],
                d["confidence"],
                d["classification"],
                d["method"],
                d["endpoint"],
                d["environment"],
                d.get("owasp_category") or "",
                d["expected_result"],
                d["actual_result"],
                d["business_impact"],
                d["reproduction_status"],
                d["retest_status"],
                d.get("trace_id") or "",
                d.get("generated_test_path") or "",
            ])
        return buf.getvalue()

    def export_jira(self, summary: RunSummary, defects: list[DefectFinding], project_key: str = "APIQA") -> str:
        issues: list[dict[str, Any]] = []
        for d in self._sanitize_defects(defects):
            steps = "\n".join(f"# {s}" for s in d.get("reproduction_steps", []))
            preconds = "\n".join(f"* {p}" for p in d.get("preconditions", []))
            evidence = "\n".join(f"* {e}" for e in d.get("supporting_evidence", []))
            desc = (
                f"h3. Environment & Endpoint\n"
                f"*Environment:* {d['environment']} ({summary.target_base_url})\n"
                f"*Endpoint:* {{code}}{d['method']} {d['endpoint']}{{code}}\n"
                f"*Confidence:* {d['confidence']} | *Classification:* {d['classification']} | *Reproduction:* {d['reproduction_status']}\n"
                f"*Trace ID:* {d.get('trace_id') or 'N/A'}\n\n"
                f"h3. Preconditions\n{preconds}\n\n"
                f"h3. Reproduction Steps\n{steps}\n\n"
                f"h3. Expected vs Actual\n"
                f"*Expected:* {d['expected_result']}\n"
                f"*Actual:* {d['actual_result']}\n\n"
                f"h3. Business Impact\n{d['business_impact']}\n\n"
                f"h3. Sanitized Request\n{{code:json}}\n{json.dumps(d.get('sanitized_request', {}), indent=2)}\n{{code}}\n\n"
                f"h3. Sanitized Response\n{{code:json}}\n{json.dumps(d.get('sanitized_response', {}), indent=2)}\n{{code}}\n\n"
                f"h3. Supporting Evidence\n{evidence}\n\n"
                f"h3. Suggested Investigation\n{d.get('suggested_investigation', '')}"
            )
            labels = ["ai-api-qa", d["category"], d["classification"]]
            if d.get("owasp_category"):
                labels.append("owasp-api-security")
            issues.append({
                "fields": {
                    "project": {"key": project_key},
                    "issuetype": {"name": "Bug"},
                    "summary": f"[{d['defect_id']}] {d['title']}",
                    "priority": {"name": JIRA_PRIORITY_MAP.get(d["severity"], "Medium")},
                    "labels": labels,
                    "description": desc,
                }
            })
        return json.dumps({"issueUpdates": issues}, indent=2)

    def export_markdown(
        self,
        summary: RunSummary,
        defects: list[DefectFinding],
        performance: list[PerformanceRunResult] | None = None,
        migration: list[MigrationComparisonResult] | None = None,
    ) -> str:
        sanitized = self._sanitize_defects(defects)
        lines = [
            f"# API Quality & Performance Engineering Report — `{summary.run_id}`",
            "",
            "## Executive Summary",
            "",
            "| Metric | Value |",
            "|---|---|",
            f"| Target | `{summary.target_base_url}` ({summary.environment}) |",
            f"| Mode / Provider | `{summary.mode.value}` / `{summary.provider.value}` (`{summary.model_name}`) |",
            f"| Status | `{summary.status.value}` |",
            f"| Endpoints Discovered / Tested | {summary.endpoints_discovered} / {summary.endpoints_tested} ({summary.coverage_pct}%) |",
            f"| Confirmed / Suspected Defects | **{summary.confirmed_defects}** / {summary.suspected_defects} |",
            f"| Pass Rate | {summary.pass_rate}% ({summary.passed_checks} passed / {summary.failed_checks} failed) |",
            f"| Total Requests (Duplicates) | {summary.total_requests} ({summary.duplicate_requests}) |",
            f"| Execution Time | {summary.duration_seconds}s |",
            f"| Estimated AI Cost | \\${summary.estimated_cost_usd:.4f} ({summary.tokens_used} tokens) |",
            "",
        ]
        if summary.skipped_checks:
            lines.extend(["## Checks Without a Result", "", *(f"- {s.describe()}" for s in summary.skipped_checks), ""])
        lines.extend(["## Defect Findings", ""])
        if not sanitized:
            lines.append("_No defects detected in this run._")
        for d in sanitized:
            lines.extend([
                f"### {d['defect_id']}: {d['title']}",
                f"- **Severity:** `{d['severity'].upper()}` | **Confidence:** `{d['confidence'].upper()}` | **Classification:** `{d['classification']}` | **Reproduction:** `{d['reproduction_status']}`",
                f"- **Endpoint:** `{d['method']} {d['endpoint']}` | **Environment:** `{d['environment']}` | **Trace ID:** `{d.get('trace_id') or 'N/A'}`",
                f"- **Expected Result:** {d['expected_result']}",
                f"- **Actual Result:** {d['actual_result']}",
                f"- **Business Impact:** {d['business_impact']}",
                f"- **Suggested Investigation:** {d.get('suggested_investigation', '')}",
                f"- **Generated Regression Test:** `{d.get('generated_test_path') or 'Not yet generated'}`",
                "",
                "**Reproduction Steps:**",
            ])
            for idx, step in enumerate(d.get("reproduction_steps", []), 1):
                lines.append(f"{idx}. {step}")
            lines.extend([
                "",
                "**Sanitized Request:**",
                "```json",
                json.dumps(d.get("sanitized_request", {}), indent=2),
                "```",
                "**Sanitized Response:**",
                "```json",
                json.dumps(d.get("sanitized_response", {}), indent=2)[:1500],
                "```",
                "",
            ])

        if performance:
            lines.extend(["## Performance Engineering Summary", "", "| Profile | Engine | Endpoint | VUs | P50 (ms) | P95 (ms) | P99 (ms) | RPS | Status |", "|---|---|---|---:|---:|---:|---:|---:|---|"])
            for p in performance:
                lines.append(
                    f"| `{p.profile}` | `{p.engine}` | `{p.endpoint}` | {p.vus} | {p.p50_ms} | {p.p95_ms} | {p.p99_ms} | {p.throughput_rps} | {'PASS' if p.thresholds_passed else 'FAIL'} |"
                )
            lines.append("")

        if migration:
            lines.extend(["## API Migration & Parity Summary", ""])
            for m in migration:
                lines.append(f"- **Engine:** `{m.spec_diff_engine}` | **Breaking Changes:** {len(m.breaking_changes)} | **Runtime Parity:** {m.parity_pass_rate}% | **Avg Latency Delta:** {m.avg_latency_delta_ms}ms")
            lines.append("")

        return "\n".join(lines)

    def export_html(
        self,
        summary: RunSummary,
        defects: list[DefectFinding],
        performance: list[PerformanceRunResult] | None = None,
        migration: list[MigrationComparisonResult] | None = None,
    ) -> str:
        sanitized = self._sanitize_defects(defects)
        sev_colors = {"critical": "#dc2626", "high": "#ea580c", "medium": "#d97706", "low": "#2563eb"}
        cards_html = []
        for d in sanitized:
            sc = sev_colors.get(d["severity"], "#475569")
            steps_li = "".join(f"<li>{html.escape(s)}</li>" for s in d.get("reproduction_steps", []))
            ev_li = "".join(f"<li>{html.escape(e)}</li>" for e in d.get("supporting_evidence", []))
            req_pre = html.escape(json.dumps(d.get("sanitized_request", {}), indent=2))
            resp_pre = html.escape(json.dumps(d.get("sanitized_response", {}), indent=2)[:2000])
            cards_html.append(f"""
            <div class="card">
              <div class="card-head">
                <span class="badge" style="background:{sc}">{html.escape(d['severity'].upper())}</span>
                <span class="badge-outline">{html.escape(d['classification'].upper())}</span>
                <span class="badge-outline">Confidence: {html.escape(d['confidence'].upper())}</span>
                <strong>{html.escape(d['defect_id'])}</strong> — {html.escape(d['title'])}
              </div>
              <div class="meta">
                <code>{html.escape(d['method'])} {html.escape(d['endpoint'])}</code> &middot; Env: {html.escape(d['environment'])} &middot; Repro: {html.escape(d['reproduction_status'])} &middot; Trace: <code>{html.escape(d.get('trace_id') or 'N/A')}</code>
              </div>
              <div class="grid2">
                <div><h4>Expected Result</h4><p>{html.escape(d['expected_result'])}</p></div>
                <div><h4>Actual Result</h4><p>{html.escape(d['actual_result'])}</p></div>
              </div>
              <h4>Business Impact</h4><p>{html.escape(d['business_impact'])}</p>
              <h4>Suggested Investigation</h4><p>{html.escape(d.get('suggested_investigation', ''))}</p>
              <h4>Reproduction Steps</h4><ol>{steps_li}</ol>
              <h4>Supporting Evidence</h4><ul>{ev_li}</ul>
              <div class="grid2">
                <div><h4>Sanitized Request</h4><pre>{req_pre}</pre></div>
                <div><h4>Sanitized Response</h4><pre>{resp_pre}</pre></div>
              </div>
            </div>
            """)

        skipped_li = "".join(f"<li>{html.escape(s.describe())}</li>" for s in summary.skipped_checks)
        skipped_html = f'<h2>Checks Without a Result</h2><div class="card"><ul>{skipped_li}</ul></div>' if skipped_li else ""

        return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<title>API Quality Report — {html.escape(summary.run_id)}</title>
<style>
  body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif; background:#f8fafc; color:#0f172a; margin:0; padding:32px; }}
  .wrap {{ max-width:1100px; margin:0 auto; }}
  h1 {{ margin:0 0 8px; font-size:24px; }}
  .sub {{ color:#475569; margin-bottom:24px; }}
  .kpis {{ display:grid; grid-template-columns:repeat(4,1fr); gap:12px; margin-bottom:28px; }}
  .kpi {{ background:#fff; border:1px solid #e2e8f0; border-radius:10px; padding:16px; }}
  .kpi .lbl {{ font-size:12px; color:#64748b; text-transform:uppercase; }}
  .kpi .val {{ font-size:24px; font-weight:700; margin-top:4px; }}
  .card {{ background:#fff; border:1px solid #e2e8f0; border-radius:10px; padding:20px; margin-bottom:16px; }}
  .card-head {{ display:flex; align-items:center; gap:8px; flex-wrap:wrap; font-size:15px; margin-bottom:8px; }}
  .badge {{ color:#fff; padding:2px 8px; border-radius:999px; font-size:11px; font-weight:700; }}
  .badge-outline {{ border:1px solid #cbd5e1; color:#334155; padding:2px 8px; border-radius:999px; font-size:11px; }}
  .meta {{ color:#475569; font-size:13px; margin-bottom:12px; }}
  .grid2 {{ display:grid; grid-template-columns:1fr 1fr; gap:14px; }}
  h4 {{ font-size:12px; text-transform:uppercase; color:#64748b; margin:10px 0 4px; }}
  pre {{ background:#0f172a; color:#e2e8f0; padding:12px; border-radius:8px; overflow:auto; font-size:12px; max-height:240px; }}
  code {{ background:#f1f5f9; padding:2px 6px; border-radius:4px; font-size:12px; }}
</style>
</head>
<body>
<div class="wrap">
  <h1>AI API Quality &amp; Performance Engineering Report</h1>
  <div class="sub">Run <code>{html.escape(summary.run_id)}</code> &middot; Target <code>{html.escape(summary.target_base_url)}</code> &middot; Provider <code>{html.escape(summary.provider.value)}</code> &middot; Mode <code>{html.escape(summary.mode.value)}</code></div>
  <div class="kpis">
    <div class="kpi"><div class="lbl">Confirmed Defects</div><div class="val" style="color:#dc2626">{summary.confirmed_defects}</div></div>
    <div class="kpi"><div class="lbl">Endpoint Coverage</div><div class="val">{summary.coverage_pct}%</div></div>
    <div class="kpi"><div class="lbl">Check Pass Rate</div><div class="val">{summary.pass_rate}%</div></div>
    <div class="kpi"><div class="lbl">Execution / AI Cost</div><div class="val">{summary.duration_seconds}s / ${summary.estimated_cost_usd:.4f}</div></div>
  </div>
  {skipped_html}
  <h2>Defect Findings ({len(sanitized)})</h2>
  {"".join(cards_html) or "<p>No defects reported.</p>"}
</div>
</body>
</html>"""

    def export_pdf(
        self,
        summary: RunSummary,
        defects: list[DefectFinding],
        performance: list[PerformanceRunResult] | None = None,
    ) -> bytes:
        buf = io.BytesIO()
        doc = SimpleDocTemplate(buf, pagesize=letter, leftMargin=40, rightMargin=40, topMargin=40, bottomMargin=40)
        styles = getSampleStyleSheet()
        title_style = ParagraphStyle("TitleCustom", parent=styles["Heading1"], fontSize=16, spaceAfter=8)
        h2_style = ParagraphStyle("H2Custom", parent=styles["Heading2"], fontSize=12, spaceBefore=12, spaceAfter=6)
        body_style = ParagraphStyle("BodyCustom", parent=styles["Normal"], fontSize=9, leading=12)

        story: list[Any] = [
            Paragraph("AI API Quality & Performance Engineering Report", title_style),
            Paragraph(
                f"Run ID: {html.escape(summary.run_id)} | Target: {html.escape(summary.target_base_url)} | "
                f"Mode: {summary.mode.value} | Provider: {summary.provider.value}",
                body_style,
            ),
            Spacer(1, 10),
        ]

        kpi_table = Table(
            [
                ["Endpoints Tested", "Coverage", "Confirmed Defects", "Pass Rate", "Duration", "AI Cost"],
                [
                    f"{summary.endpoints_tested}/{summary.endpoints_discovered}",
                    f"{summary.coverage_pct}%",
                    str(summary.confirmed_defects),
                    f"{summary.pass_rate}%",
                    f"{summary.duration_seconds}s",
                    f"${summary.estimated_cost_usd:.4f}",
                ],
            ],
            colWidths=[85, 70, 95, 70, 70, 75],
        )
        kpi_table.setStyle(
            TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0f172a")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTSIZE", (0, 0), (-1, -1), 8),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
                ("ALIGN", (0, 0), (-1, -1), "CENTER"),
                ("PADDING", (0, 0), (-1, -1), 6),
            ])
        )
        story.extend([kpi_table, Spacer(1, 14)])
        if summary.skipped_checks:
            story.append(Paragraph("Checks Without a Result", h2_style))
            story.extend(Paragraph(html.escape(s.describe()), body_style) for s in summary.skipped_checks)
        story.extend([Paragraph(f"Confirmed & Suspected Defects ({len(defects)})", h2_style)])

        for d in self._sanitize_defects(defects):
            story.append(
                Paragraph(
                    f"<b>[{html.escape(d['severity'].upper())}] {html.escape(d['defect_id'])}: {html.escape(d['title'])}</b>",
                    body_style,
                )
            )
            story.append(
                Paragraph(
                    f"Endpoint: {html.escape(d['method'])} {html.escape(d['endpoint'])} | "
                    f"Confidence: {d['confidence']} | Status: {d['classification']} | Trace: {html.escape(d.get('trace_id') or 'N/A')}",
                    body_style,
                )
            )
            story.append(Paragraph(f"<b>Expected:</b> {html.escape(d['expected_result'])}", body_style))
            story.append(Paragraph(f"<b>Actual:</b> {html.escape(d['actual_result'])}", body_style))
            story.append(Paragraph(f"<b>Impact:</b> {html.escape(d['business_impact'])}", body_style))
            story.append(Spacer(1, 8))

        if performance:
            story.append(Paragraph("Performance Engineering Results", h2_style))
            p_rows = [["Profile", "Engine", "Endpoint", "VUs", "P50 (ms)", "P95 (ms)", "P99 (ms)", "Status"]]
            for p in performance:
                p_rows.append([p.profile, p.engine, p.endpoint, str(p.vus), str(p.p50_ms), str(p.p95_ms), str(p.p99_ms), "PASS" if p.thresholds_passed else "FAIL"])
            pt = Table(p_rows, colWidths=[60, 65, 105, 35, 55, 55, 55, 45])
            pt.setStyle(
                TableStyle([
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1e293b")),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("FONTSIZE", (0, 0), (-1, -1), 8),
                    ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
                    ("PADDING", (0, 0), (-1, -1), 4),
                ])
            )
            story.append(pt)

        doc.build(story)
        return buf.getvalue()
