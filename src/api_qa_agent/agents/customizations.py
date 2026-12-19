"""Natural-language QA instruction parser for user customizations in Exploratory runs.

Translates plain-English test focus, exclusions, latency SLOs, and simple field assertions
into deterministic planning & validation constraints while NEVER weakening safety guardrails.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any


KNOWN_DOMAIN_HINTS = (
    "shipment",
    "tracking",
    "status",
    "driver",
    "route",
    "geofence",
    "address",
    "billing",
    "invoice",
    "pod",
    "notification",
    "international",
    "customs",
    "auth",
    "health",
)


@dataclass
class ParsedCustomizations:
    raw_instructions: str
    focus_paths: list[str] = field(default_factory=list)
    exclude_paths: list[str] = field(default_factory=list)
    latency_threshold_ms: float | None = None
    custom_assertions: list[dict[str, Any]] = field(default_factory=list)
    enforce_read_only: bool = False
    summary_notes: list[str] = field(default_factory=list)


def parse_user_instructions(text: str) -> ParsedCustomizations:
    """Parse plain-English QA customizations into structured constraints."""
    parsed = ParsedCustomizations(raw_instructions=text.strip())
    if not text or not text.strip():
        return parsed

    lower = text.lower()

    # 1. Read-only tightening (chat can tighten safety, NEVER weaken allowlist/destructive gates)
    if any(p in lower for p in ("read-only", "read only", "do not mutate", "no writes", "get only")):
        parsed.enforce_read_only = True
        parsed.summary_notes.append("Safety tightened: Read-Only mode enabled.")

    # 2. Latency SLO threshold (e.g., "under 150ms", "latency < 200 ms", "below 100ms")
    lat_match = re.search(
        r"(?:latency|response\s*time|p95|sla|slo)[^0-9]{0,25}(?:under|below|<=|<|less\s+than)\s*(\d+(?:\.\d+)?)\s*ms",
        lower,
    )
    if not lat_match:
        lat_match = re.search(r"(?:under|below|<=|<)\s*(\d+(?:\.\d+)?)\s*ms", lower)
    if lat_match:
        ms = float(lat_match.group(1))
        if 10.0 <= ms <= 30000.0:
            parsed.latency_threshold_ms = ms
            parsed.summary_notes.append(f"Response-time threshold set to <= {ms:.0f}ms.")

    # 3. Exclude / skip clauses (split by sentence/semicolon/clause)
    clauses = re.split(r"[.;\n]+", text)
    for clause in clauses:
        cl = clause.lower().strip()
        if not cl:
            continue
        # Exclusions: "skip notifications", "exclude /api/v1/routes", "ignore geofences"
        if any(w in cl for w in ("skip ", "exclude ", "ignore ", "avoid ", "without ")):
            # Extract explicit /paths
            for p in re.findall(r"/[a-zA-Z0-9_/{}\-]+", clause):
                if p not in parsed.exclude_paths:
                    parsed.exclude_paths.append(p)
            # Extract known domain nouns mentioned after skip/exclude/ignore
            after = re.split(r"\b(?:skip|exclude|ignore|avoid|without)\b", cl, maxsplit=1)[-1]
            for kw in KNOWN_DOMAIN_HINTS:
                if kw in after and kw not in parsed.exclude_paths:
                    parsed.exclude_paths.append(kw)

        # Focus clauses: "focus on billing and international customs", "test only /api/v1/shipments"
        if any(w in cl for w in ("focus ", "only ", "prioritize ", "concentrate ", "target ")):
            # Only inspect the portion BEFORE any skip/exclude keyword in the same clause
            before_skip = re.split(r"\b(?:skip|exclude|ignore|avoid|without)\b", cl, maxsplit=1)[0]
            for p in re.findall(r"/[a-zA-Z0-9_/{}\-]+", clause[: len(before_skip) + 15]):
                if p not in parsed.focus_paths and p not in parsed.exclude_paths:
                    parsed.focus_paths.append(p)
            for kw in KNOWN_DOMAIN_HINTS:
                if kw in before_skip and kw not in parsed.focus_paths and kw not in parsed.exclude_paths:
                    parsed.focus_paths.append(kw)

    # 4. Field assertions: e.g. "never returns total_cents <= 0" or "weight_kg > 0"
    never_le = re.findall(r"never\s+(?:returns?|has|allows?)\s+([a-zA-Z_][a-zA-Z0-9_]*)\s*(<=|<|==)\s*(-?\d+(?:\.\d+)?)", lower)
    for field_name, op, val_s in never_le:
        val = float(val_s)
        inv_op = ">" if op == "<=" else ">=" if op == "<" else "!="
        parsed.custom_assertions.append({"field": field_name, "op": inv_op, "value": val, "source": "user_chat"})

    direct_cmp = re.findall(r"\b([a-zA-Z_][a-zA-Z0-9_]*)\s*(>=|>|<=|<)\s*(-?\d+(?:\.\d+)?)", lower)
    for field_name, op, val_s in direct_cmp:
        if field_name in ("latency", "p95", "p99", "ms", "status", "http"):
            continue
        # Avoid duplicating negated matches
        if any(a["field"] == field_name for a in parsed.custom_assertions):
            continue
        parsed.custom_assertions.append({"field": field_name, "op": op, "value": float(val_s), "source": "user_chat"})

    if parsed.focus_paths:
        parsed.summary_notes.append(f"Prioritizing endpoints matching: {', '.join(parsed.focus_paths)}.")
    if parsed.exclude_paths:
        parsed.summary_notes.append(f"Excluding endpoints matching: {', '.join(parsed.exclude_paths)}.")
    if parsed.custom_assertions:
        desc = ", ".join(f"{a['field']} {a['op']} {a['value']}" for a in parsed.custom_assertions)
        parsed.summary_notes.append(f"Added deterministic field assertions: {desc}.")

    if not parsed.summary_notes:
        parsed.summary_notes.append(
            "Instructions recorded and passed to the exploratory planner & AI provider context (all code-enforced safety guardrails remain active)."
        )

    return parsed


def endpoint_matches_filters(path: str, tags: list[str], patterns: list[str]) -> bool:
    haystack = f"{path.lower()} {' '.join(t.lower() for t in tags)}"
    return any(p.lower() in haystack for p in patterns)


def evaluate_custom_assertion(body: Any, rule: dict[str, Any]) -> tuple[bool, str]:
    """Evaluate a user-supplied numeric field assertion against a JSON response body."""
    if not isinstance(body, dict):
        return True, ""
    field_name = str(rule.get("field", ""))
    if field_name not in body or not isinstance(body[field_name], (int, float)):
        return True, ""
    actual = float(body[field_name])
    target = float(rule.get("value", 0))
    op = str(rule.get("op", ">"))
    ok = {
        ">": actual > target,
        ">=": actual >= target,
        "<": actual < target,
        "<=": actual <= target,
        "!=": actual != target,
        "==": actual == target,
    }.get(op, True)
    return ok, f"User rule '{field_name} {op} {target}' evaluated on {field_name}={actual}"
