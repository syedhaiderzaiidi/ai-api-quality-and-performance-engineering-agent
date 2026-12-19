"""OpenTelemetry traceparent generation and distributed trace correlation."""

from __future__ import annotations

import secrets
from typing import Any

import httpx


def generate_traceparent() -> tuple[str, str]:
    """Generate a W3C traceparent header value and return (trace_id, traceparent)."""
    trace_id = secrets.token_hex(16)
    span_id = secrets.token_hex(8)
    traceparent = f"00-{trace_id}-{span_id}-01"
    return trace_id, traceparent


class OTelTraceCorrelator:
    """Queries an authorized telemetry endpoint to inspect spans correlated with an API request."""

    def __init__(self, telemetry_base_url: str | None = None, client: httpx.AsyncClient | None = None) -> None:
        self.telemetry_base_url = telemetry_base_url.rstrip("/") if telemetry_base_url else None
        self._client = client

    async def fetch_trace_spans(self, trace_id: str) -> list[dict[str, Any]]:
        if not self.telemetry_base_url or not trace_id:
            return []
        url = f"{self.telemetry_base_url}/_telemetry/traces/{trace_id}"
        try:
            if self._client is not None:
                resp = await self._client.get(url, timeout=3.0)
            else:
                async with httpx.AsyncClient(timeout=3.0) as c:
                    resp = await c.get(url)
            if resp.status_code == 200:
                data = resp.json()
                return list(data.get("spans", []))
        except Exception:
            return []
        return []

    @staticmethod
    def find_error_spans(spans: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return [s for s in spans if str(s.get("status", "")).upper() == "ERROR"]
