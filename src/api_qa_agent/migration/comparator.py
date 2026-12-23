"""API Migration Comparator: oasdiff breaking-change detection + deterministic runtime parity testing."""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any

import httpx

from api_qa_agent.core.models import MigrationComparisonResult, RuntimeParityItem
from api_qa_agent.core.policy import SafetyPolicy


def find_oasdiff_binary() -> str | None:
    env_bin = os.environ.get("OASDIFF_BIN")
    if env_bin and Path(env_bin).exists():
        return env_bin
    for candidate in (Path.cwd() / ".tools" / "oasdiff.exe", Path.cwd() / ".tools" / "oasdiff"):
        if candidate.exists():
            return str(candidate)
    return shutil.which("oasdiff")


def _strip_excluded(obj: Any, excluded: set[str]) -> Any:
    if isinstance(obj, dict):
        return {k: _strip_excluded(v, excluded) for k, v in obj.items() if k not in excluded}
    if isinstance(obj, list):
        return [_strip_excluded(x, excluded) for x in obj]
    return obj


def _structural_openapi_diff(
    legacy_spec: dict[str, Any], replacement_spec: dict[str, Any]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Deterministic Python structural OpenAPI diff fallback when oasdiff binary is unavailable."""
    breaking: list[dict[str, Any]] = []
    non_breaking: list[dict[str, Any]] = []

    p1 = legacy_spec.get("paths", {})
    p2 = replacement_spec.get("paths", {})

    for path, methods in p1.items():
        if path.startswith("/_telemetry"):
            continue
        if path not in p2:
            breaking.append({"id": "endpoint-path-deleted", "level": "ERR", "path": path, "text": f"Path removed in replacement API: {path}"})
            continue
        if isinstance(methods, dict) and isinstance(p2[path], dict):
            for m in methods:
                if m.lower() in ("get", "post", "put", "patch", "delete") and m not in p2[path]:
                    breaking.append({"id": "endpoint-method-deleted", "level": "ERR", "path": path, "operation": m.upper(), "text": f"Operation {m.upper()} {path} removed"})

    for path in p2:
        if path not in p1 and not path.startswith("/_telemetry"):
            non_breaking.append({"id": "endpoint-path-added", "level": "INFO", "path": path, "text": f"New path added in replacement API: {path}"})

    return breaking, non_breaking


def _diff_json(a: Any, b: Any, prefix: str = "") -> list[str]:
    diffs: list[str] = []
    if type(a) is not type(b):
        diffs.append(f"{prefix or '<root>'}: type mismatch legacy={type(a).__name__}({a!r}) vs replacement={type(b).__name__}({b!r})")
        return diffs
    if isinstance(a, dict):
        keys_a, keys_b = set(a.keys()), set(b.keys())
        for k in sorted(keys_a - keys_b):
            diffs.append(f"{prefix}.{k}".lstrip(".") + ": removed in replacement")
        for k in sorted(keys_b - keys_a):
            diffs.append(f"{prefix}.{k}".lstrip(".") + ": added in replacement")
        for k in sorted(keys_a & keys_b):
            diffs.extend(_diff_json(a[k], b[k], f"{prefix}.{k}".lstrip(".")))
    elif isinstance(a, list):
        if len(a) != len(b):
            diffs.append(f"{prefix or '<root>'}: array length legacy={len(a)} vs replacement={len(b)}")
        for idx, (xa, xb) in enumerate(zip(a, b)):
            diffs.extend(_diff_json(xa, xb, f"{prefix}[{idx}]"))
    elif a != b:
        diffs.append(f"{prefix or '<root>'}: value mismatch legacy={a!r} vs replacement={b!r}")
    return diffs


class MigrationParityComparator:
    """Compares Legacy vs Replacement APIs at both OpenAPI specification (oasdiff) and runtime payload levels."""

    def __init__(self, policy: SafetyPolicy) -> None:
        self.policy = policy

    async def compare(
        self,
        run_id: str,
        legacy_base_url: str,
        replacement_base_url: str,
        requests_to_compare: list[dict[str, Any]],
        excluded_fields: list[str] | None = None,
        auth_headers_legacy: dict[str, str] | None = None,
        auth_headers_replacement: dict[str, str] | None = None,
        legacy_client: httpx.AsyncClient | None = None,
        replacement_client: httpx.AsyncClient | None = None,
    ) -> MigrationComparisonResult:
        self.policy.check_url_allowed(legacy_base_url)
        self.policy.check_url_allowed(replacement_base_url)

        excl = set(
            excluded_fields
            or [
                "clearance_id", "shipment_id", "tracking_number", "created_at", "updated_at", "timestamp",
                "request_id", "trace_id", "api_version",
            ]
        )

        # 1. Fetch OpenAPI specs from both environments
        legacy_spec = await self._fetch_openapi(legacy_base_url, legacy_client)
        repl_spec = await self._fetch_openapi(replacement_base_url, replacement_client)

        breaking: list[dict[str, Any]] = []
        non_breaking: list[dict[str, Any]] = []
        spec_engine = "python_structural"

        if legacy_spec and repl_spec:
            oasdiff_bin = find_oasdiff_binary()
            if oasdiff_bin:
                breaking, non_breaking = await self._run_oasdiff(oasdiff_bin, legacy_spec, repl_spec)
                spec_engine = "oasdiff"
            else:
                breaking, non_breaking = _structural_openapi_diff(legacy_spec, repl_spec)

        # 2. Execute equivalent requests across both environments and compare parity
        comparisons: list[RuntimeParityItem] = []
        for req in requests_to_compare:
            method = str(req.get("method", "GET")).upper()
            path = str(req.get("path", "/health"))
            body = req.get("body")
            query = req.get("query_params")

            url_l = f"{legacy_base_url.rstrip('/')}/{path.lstrip('/')}"
            url_r = f"{replacement_base_url.rstrip('/')}/{path.lstrip('/')}"
            self.policy.check_request(method, url_l)
            self.policy.check_request(method, url_r)

            st_l, body_l, lat_l = await self._send(url_l, method, auth_headers_legacy, query, body, legacy_client)
            st_r, body_r, lat_r = await self._send(url_r, method, auth_headers_replacement, query, body, replacement_client)

            norm_l = _strip_excluded(body_l, excl)
            norm_r = _strip_excluded(body_r, excl)
            diffs = _diff_json(norm_l, norm_r)
            status_match = st_l == st_r
            if not status_match:
                diffs.insert(0, f"HTTP status mismatch: legacy={st_l} vs replacement={st_r}")

            schema_match = not any("removed in replacement" in d or "type mismatch" in d for d in diffs)
            payload_match = len(diffs) == 0

            comparisons.append(
                RuntimeParityItem(
                    endpoint=path,
                    method=method,
                    legacy_status=st_l,
                    replacement_status=st_r,
                    status_match=status_match,
                    schema_match=schema_match,
                    payload_match=payload_match,
                    differences=diffs,
                    legacy_latency_ms=lat_l,
                    replacement_latency_ms=lat_r,
                    latency_delta_ms=round(lat_r - lat_l, 2),
                )
            )

        passed = sum(1 for c in comparisons if c.payload_match and c.status_match)
        parity_rate = round((passed / len(comparisons) * 100.0) if comparisons else 100.0, 1)
        avg_delta = round(sum(c.latency_delta_ms for c in comparisons) / len(comparisons), 2) if comparisons else 0.0

        return MigrationComparisonResult(
            id=f"mig_{uuid.uuid4().hex[:10]}",
            run_id=run_id,
            legacy_base_url=legacy_base_url,
            replacement_base_url=replacement_base_url,
            spec_diff_engine=spec_engine,
            breaking_changes=breaking,
            non_breaking_changes=non_breaking,
            runtime_comparisons=comparisons,
            excluded_fields=sorted(excl),
            parity_pass_rate=parity_rate,
            avg_latency_delta_ms=avg_delta,
        )

    async def _fetch_openapi(self, base_url: str, client: httpx.AsyncClient | None) -> dict[str, Any] | None:
        url = f"{base_url.rstrip('/')}/openapi.json"
        try:
            if client is not None:
                resp = await client.get(url, timeout=8.0)
            else:
                async with httpx.AsyncClient(timeout=8.0) as c:
                    resp = await c.get(url)
            if resp.status_code == 200:
                return resp.json()
        except Exception:
            return None
        return None

    async def _run_oasdiff(
        self, oasdiff_bin: str, legacy_spec: dict[str, Any], repl_spec: dict[str, Any]
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        with tempfile.TemporaryDirectory() as tmpdir:
            f1 = Path(tmpdir) / "legacy.json"
            f2 = Path(tmpdir) / "replacement.json"
            f1.write_text(json.dumps(legacy_spec), encoding="utf-8")
            f2.write_text(json.dumps(repl_spec), encoding="utf-8")

            proc_brk = await asyncio.to_thread(
                subprocess.run,
                [oasdiff_bin, "breaking", str(f1), str(f2), "--format", "json"],
                capture_output=True,
                text=True,
                timeout=30,
            )
            proc_chg = await asyncio.to_thread(
                subprocess.run,
                [oasdiff_bin, "changelog", str(f1), str(f2), "--format", "json"],
                capture_output=True,
                text=True,
                timeout=30,
            )

        breaking: list[dict[str, Any]] = []
        non_breaking: list[dict[str, Any]] = []
        try:
            parsed_brk = json.loads(proc_brk.stdout or "[]")
            if isinstance(parsed_brk, list):
                breaking = parsed_brk
        except json.JSONDecodeError:
            pass
        try:
            parsed_chg = json.loads(proc_chg.stdout or "[]")
            if isinstance(parsed_chg, list):
                brk_ids = {(b.get("id"), b.get("path"), b.get("operation")) for b in breaking if isinstance(b, dict)}
                non_breaking = [
                    c for c in parsed_chg
                    if isinstance(c, dict) and (c.get("id"), c.get("path"), c.get("operation")) not in brk_ids
                ]
        except json.JSONDecodeError:
            pass
        return breaking, non_breaking

    async def _send(
        self,
        url: str,
        method: str,
        headers: dict[str, str] | None,
        query: dict[str, Any] | None,
        body: Any,
        client: httpx.AsyncClient | None,
    ) -> tuple[int, Any, float]:
        t0 = time.perf_counter()
        try:
            if client is not None:
                resp = await client.request(method, url, headers=headers, params=query, json=body, timeout=10.0)
            else:
                async with httpx.AsyncClient(timeout=10.0) as c:
                    resp = await c.request(method, url, headers=headers, params=query, json=body)
            lat = round((time.perf_counter() - t0) * 1000.0, 2)
            try:
                data = resp.json()
            except Exception:
                data = resp.text
            return resp.status_code, data, lat
        except Exception as exc:
            return 0, {"error": str(exc)}, round((time.perf_counter() - t0) * 1000.0, 2)
