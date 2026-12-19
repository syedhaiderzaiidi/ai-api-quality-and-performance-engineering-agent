"""Compact execution memory to track extracted entities, coverage, and prevent duplicate requests."""

from __future__ import annotations

import hashlib
import json
from typing import Any


class ExecutionMemory:
    """Maintains compact state across multi-step API workflows without blowing up LLM context."""

    def __init__(self) -> None:
        self.tokens_by_role: dict[str, str] = {}
        self.tenants_by_role: dict[str, str] = {}
        self.extracted_ids: dict[str, list[str]] = {}
        self.seen_signatures: set[str] = set()
        self.duplicate_count: int = 0
        self.tested_endpoints: set[str] = set()
        self.endpoint_outcomes: dict[str, dict[str, int]] = {}
        self.recent_summaries: list[str] = []

    def request_signature(
        self,
        method: str,
        url: str,
        body: Any = None,
        headers_subset: dict[str, str] | None = None,
    ) -> str:
        canonical = json.dumps(
            {
                "m": method.upper(),
                "u": url,
                "b": body,
                "h": sorted((headers_subset or {}).items()),
            },
            sort_keys=True,
            default=str,
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]

    def mark_or_detect_duplicate(self, sig: str, allow_repeat: bool = False) -> bool:
        """Return True if this exact request was already executed (duplicate)."""
        if sig in self.seen_signatures:
            if not allow_repeat:
                self.duplicate_count += 1
            return True
        self.seen_signatures.add(sig)
        return False

    def record_id(self, key: str, value: str) -> None:
        if not value:
            return
        bucket = self.extracted_ids.setdefault(key, [])
        if value not in bucket:
            bucket.append(value)

    def get_id(self, key: str, index: int = 0) -> str | None:
        vals = self.extracted_ids.get(key)
        if not vals or index >= len(vals):
            return None
        return vals[index]

    def extract_from_response(self, body: Any) -> None:
        if isinstance(body, dict):
            for key in (
                "shipment_id",
                "tracking_number",
                "driver_id",
                "route_id",
                "notification_id",
                "pod_id",
                "clearance_id",
                "invoice_id",
                "id",
            ):
                val = body.get(key)
                if isinstance(val, str) and val:
                    self.record_id(key, val)
            if isinstance(body.get("items"), list):
                for item in body["items"][:5]:
                    self.extract_from_response(item)
            if isinstance(body.get("drivers"), list):
                for item in body["drivers"][:5]:
                    self.extract_from_response(item)
            if isinstance(body.get("routes"), list):
                for item in body["routes"][:5]:
                    self.extract_from_response(item)
        elif isinstance(body, list):
            for item in body[:5]:
                self.extract_from_response(item)

    def record_outcome(self, endpoint_key: str, passed: bool, summary: str) -> None:
        self.tested_endpoints.add(endpoint_key)
        counts = self.endpoint_outcomes.setdefault(endpoint_key, {"passed": 0, "failed": 0})
        counts["passed" if passed else "failed"] += 1
        self.recent_summaries.append(summary)
        if len(self.recent_summaries) > 20:
            self.recent_summaries = self.recent_summaries[-20:]

    def compact_context(self) -> dict[str, Any]:
        return {
            "roles_authenticated": sorted(self.tokens_by_role.keys()),
            "extracted_entities": {k: v[:3] for k, v in self.extracted_ids.items()},
            "tested_endpoints_count": len(self.tested_endpoints),
            "endpoint_outcomes": self.endpoint_outcomes,
            "recent_actions": self.recent_summaries[-10:],
        }
