"""Grafana k6 Performance Engineering Engine (baseline, load, stress, spike, endurance)."""

from __future__ import annotations

import asyncio
import json
import math
import os
import shutil
import subprocess
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any

import httpx

from api_qa_agent.core.models import PerformanceRunResult, PerformanceThreshold
from api_qa_agent.core.policy import SafetyPolicy
from api_qa_agent.core.tls import build_ssl_context

PROFILE_CONFIGS: dict[str, dict[str, Any]] = {
    "baseline": {"default_vus": 2, "default_duration": 3},
    "load": {"default_vus": 6, "default_duration": 5},
    "stress": {"default_vus": 12, "default_duration": 6},
    "spike": {"default_vus": 15, "default_duration": 5},
    "endurance": {"default_vus": 4, "default_duration": 8},
}

MAX_SAFE_VUS = 50
MAX_SAFE_DURATION_S = 60


def find_k6_binary() -> str | None:
    env_bin = os.environ.get("K6_BIN")
    if env_bin and Path(env_bin).exists():
        return env_bin
    local_bin = Path.cwd() / ".tools" / "k6.exe"
    if local_bin.exists():
        return str(local_bin)
    local_posix = Path.cwd() / ".tools" / "k6"
    if local_posix.exists():
        return str(local_posix)
    return shutil.which("k6")


def _percentile(sorted_vals: list[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    idx = (len(sorted_vals) - 1) * (pct / 100.0)
    lo = math.floor(idx)
    hi = math.ceil(idx)
    if lo == hi:
        return round(sorted_vals[lo], 2)
    return round(sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (idx - lo), 2)


def generate_k6_script(
    url: str,
    method: str,
    profile: str,
    vus: int,
    duration_seconds: int,
    thresholds: PerformanceThreshold,
    headers: dict[str, str] | None = None,
    body: Any = None,
) -> str:
    """Generate a deterministic, self-contained Grafana k6 JS script."""
    if profile == "spike":
        d1 = max(1, duration_seconds // 3)
        d2 = max(1, duration_seconds - 2 * d1)
        options_block = f"""export const options = {{
  stages: [
    {{ duration: '{d1}s', target: {max(1, vus // 3)} }},
    {{ duration: '{d2}s', target: {vus} }},
    {{ duration: '{d1}s', target: 1 }},
  ],
  thresholds: {{
    http_req_duration: ['p(95)<{thresholds.max_p95_ms}', 'p(99)<{thresholds.max_p99_ms}'],
    http_req_failed: ['rate<{thresholds.max_error_rate}'],
  }},
}};"""
    elif profile in ("load", "stress"):
        d1 = max(1, duration_seconds // 3)
        d2 = max(1, duration_seconds - d1)
        options_block = f"""export const options = {{
  stages: [
    {{ duration: '{d1}s', target: {vus} }},
    {{ duration: '{d2}s', target: {vus} }},
  ],
  thresholds: {{
    http_req_duration: ['p(95)<{thresholds.max_p95_ms}', 'p(99)<{thresholds.max_p99_ms}'],
    http_req_failed: ['rate<{thresholds.max_error_rate}'],
  }},
}};"""
    else:
        options_block = f"""export const options = {{
  vus: {vus},
  duration: '{duration_seconds}s',
  thresholds: {{
    http_req_duration: ['p(95)<{thresholds.max_p95_ms}', 'p(99)<{thresholds.max_p99_ms}'],
    http_req_failed: ['rate<{thresholds.max_error_rate}'],
  }},
}};"""

    hdr_json = json.dumps(headers or {"Accept": "application/json"})
    body_json = json.dumps(json.dumps(body)) if body is not None else "null"
    m_lower = method.lower()

    if m_lower == "get":
        req_call = f"const res = http.get({json.dumps(url)}, {{ headers: {hdr_json} }});"
    else:
        req_call = f"const res = http.request({json.dumps(method.upper())}, {json.dumps(url)}, {body_json}, {{ headers: {hdr_json} }});"

    return f"""import http from 'k6/http';
import {{ check, sleep }} from 'k6';

{options_block}

export default function () {{
  {req_call}
  check(res, {{
    'status is 2xx': (r) => r.status >= 200 && r.status < 300,
  }});
  sleep(0.05);
}}
"""


class PerformanceEngine:
    """Executes safe, policy-guarded performance tests via Grafana k6 (or Python async fallback)."""

    def __init__(self, policy: SafetyPolicy, scripts_dir: str | Path = "data/k6_scripts") -> None:
        self.policy = policy
        self.scripts_dir = Path(scripts_dir)
        self.scripts_dir.mkdir(parents=True, exist_ok=True)

    async def run_profile(
        self,
        run_id: str,
        target_base_url: str,
        endpoint: str,
        profile: str = "load",
        method: str = "GET",
        vus: int | None = None,
        duration_seconds: int | None = None,
        thresholds: PerformanceThreshold | None = None,
        headers: dict[str, str] | None = None,
        body: Any = None,
        baseline_result: PerformanceRunResult | None = None,
        prefer_k6: bool = True,
    ) -> PerformanceRunResult:
        if profile not in PROFILE_CONFIGS:
            raise ValueError(f"Unsupported performance profile '{profile}'. Choose from {list(PROFILE_CONFIGS)}")

        url = f"{target_base_url.rstrip('/')}/{endpoint.lstrip('/')}"
        # Hard safety check: host allowlist & mutation gates enforced before load generation
        self.policy.check_request(method, url)

        prof_defaults = PROFILE_CONFIGS[profile]
        safe_vus = min(MAX_SAFE_VUS, max(1, vus or prof_defaults["default_vus"]))
        safe_dur = min(MAX_SAFE_DURATION_S, max(1, duration_seconds or prof_defaults["default_duration"]))
        thr = thresholds or PerformanceThreshold()

        script_text = generate_k6_script(url, method, profile, safe_vus, safe_dur, thr, headers=headers, body=body)
        script_path = self.scripts_dir / f"{run_id}_{profile}_{uuid.uuid4().hex[:6]}.js"
        script_path.write_text(script_text, encoding="utf-8")

        k6_bin = find_k6_binary() if prefer_k6 else None
        if k6_bin:
            result = await self._run_k6_subprocess(
                k6_bin=k6_bin,
                run_id=run_id,
                profile=profile,
                target_base_url=target_base_url,
                endpoint=endpoint,
                method=method,
                vus=safe_vus,
                duration_seconds=safe_dur,
                thresholds=thr,
                script_path=script_path,
            )
        else:
            result = await self._run_python_async_fallback(
                run_id=run_id,
                profile=profile,
                target_base_url=target_base_url,
                endpoint=endpoint,
                method=method,
                vus=safe_vus,
                duration_seconds=safe_dur,
                thresholds=thr,
                headers=headers,
                body=body,
                script_path=script_path,
            )

        # Evaluate thresholds and regression comparison against baseline
        failures: list[str] = []
        if result.p95_ms > thr.max_p95_ms:
            failures.append(f"P95 latency {result.p95_ms:.1f}ms > threshold {thr.max_p95_ms:.1f}ms")
        if result.p99_ms > thr.max_p99_ms:
            failures.append(f"P99 latency {result.p99_ms:.1f}ms > threshold {thr.max_p99_ms:.1f}ms")
        if result.error_rate > thr.max_error_rate:
            failures.append(f"Error rate {result.error_rate * 100:.2f}% > threshold {thr.max_error_rate * 100:.2f}%")
        if result.throughput_rps < thr.min_throughput_rps:
            failures.append(f"Throughput {result.throughput_rps:.2f} RPS < threshold {thr.min_throughput_rps:.2f} RPS")

        result.threshold_failures = failures
        result.thresholds_passed = len(failures) == 0

        if baseline_result and baseline_result.p95_ms > 0:
            delta_pct = round(((result.p95_ms - baseline_result.p95_ms) / baseline_result.p95_ms) * 100.0, 1)
            result.baseline_p95_ms = baseline_result.p95_ms
            result.baseline_delta_pct = delta_pct
            result.regression_detected = delta_pct > 25.0 and result.p95_ms > thr.max_p95_ms

        return result

    async def _run_k6_subprocess(
        self,
        k6_bin: str,
        run_id: str,
        profile: str,
        target_base_url: str,
        endpoint: str,
        method: str,
        vus: int,
        duration_seconds: int,
        thresholds: PerformanceThreshold,
        script_path: Path,
    ) -> PerformanceRunResult:
        with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as tmp:
            summary_path = Path(tmp.name)

        start = time.perf_counter()
        try:
            proc = await asyncio.to_thread(
                subprocess.run,
                [k6_bin, "run", "--quiet", "--summary-export", str(summary_path), str(script_path)],
                capture_output=True,
                text=True,
                timeout=duration_seconds + 30,
            )
            elapsed = max(0.1, round(time.perf_counter() - start, 2))
            if not summary_path.exists() or summary_path.stat().st_size == 0:
                raise RuntimeError(f"k6 produced no summary output (rc={proc.returncode}): {proc.stderr[:400]}")
            summary = json.loads(summary_path.read_text(encoding="utf-8"))
        finally:
            summary_path.unlink(missing_ok=True)

        metrics = summary.get("metrics", {})
        dur_m = metrics.get("http_req_duration", {})
        reqs_m = metrics.get("http_reqs", {})
        fail_m = metrics.get("http_req_failed", {})

        total_reqs = int(reqs_m.get("count", 0))
        throughput = round(float(reqs_m.get("rate", total_reqs / elapsed)), 2)
        error_rate = round(float(fail_m.get("value", 0.0)), 4)
        failed_reqs = int(fail_m.get("passes", round(total_reqs * error_rate)))

        p50 = round(float(dur_m.get("med", dur_m.get("p(50)", 0.0))), 2)
        p95 = round(float(dur_m.get("p(95)", 0.0)), 2)
        p99 = round(float(dur_m.get("p(99)", dur_m.get("max", p95))), 2)
        avg = round(float(dur_m.get("avg", 0.0)), 2)
        max_ms = round(float(dur_m.get("max", p99)), 2)

        return PerformanceRunResult(
            id=f"perf_{uuid.uuid4().hex[:10]}",
            run_id=run_id,
            profile=profile,
            engine="k6",
            target_url=target_base_url,
            endpoint=endpoint,
            method=method.upper(),
            vus=vus,
            duration_seconds=elapsed,
            total_requests=total_reqs,
            failed_requests=failed_reqs,
            throughput_rps=throughput,
            error_rate=error_rate,
            p50_ms=p50,
            p95_ms=p95,
            p99_ms=p99,
            avg_ms=avg,
            max_ms=max_ms,
            thresholds=thresholds,
            k6_script_path=str(script_path),
        )

    async def _run_python_async_fallback(
        self,
        run_id: str,
        profile: str,
        target_base_url: str,
        endpoint: str,
        method: str,
        vus: int,
        duration_seconds: int,
        thresholds: PerformanceThreshold,
        headers: dict[str, str] | None,
        body: Any,
        script_path: Path,
    ) -> PerformanceRunResult:
        url = f"{target_base_url.rstrip('/')}/{endpoint.lstrip('/')}"
        latencies: list[float] = []
        failed = 0
        start_time = time.monotonic()
        end_time = start_time + duration_seconds

        async with httpx.AsyncClient(timeout=10.0, verify=build_ssl_context()) as client:
            async def _worker() -> None:
                nonlocal failed
                while time.monotonic() < end_time:
                    t0 = time.perf_counter()
                    try:
                        r = await client.request(method.upper(), url, headers=headers, json=body)
                        if r.status_code >= 400:
                            failed += 1
                    except Exception:
                        failed += 1
                    latencies.append((time.perf_counter() - t0) * 1000.0)
                    await asyncio.sleep(0.05)

            await asyncio.gather(*[_worker() for _ in range(vus)])

        elapsed = max(0.1, round(time.monotonic() - start_time, 2))
        latencies.sort()
        total = len(latencies)
        return PerformanceRunResult(
            id=f"perf_{uuid.uuid4().hex[:10]}",
            run_id=run_id,
            profile=profile,
            engine="python_async",
            target_url=target_base_url,
            endpoint=endpoint,
            method=method.upper(),
            vus=vus,
            duration_seconds=elapsed,
            total_requests=total,
            failed_requests=failed,
            throughput_rps=round(total / elapsed, 2),
            error_rate=round(failed / total, 4) if total else 0.0,
            p50_ms=_percentile(latencies, 50),
            p95_ms=_percentile(latencies, 95),
            p99_ms=_percentile(latencies, 99),
            avg_ms=round(sum(latencies) / total, 2) if total else 0.0,
            max_ms=round(latencies[-1], 2) if latencies else 0.0,
            thresholds=thresholds,
            k6_script_path=str(script_path),
        )
