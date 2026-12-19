"""Ground-truth registry of the 15 seeded defects in the Logistics Benchmark API."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from api_qa_agent.core.models import DefectFinding


@dataclass(frozen=True)
class SeededDefectSpec:
    defect_code: str
    title: str
    category: str
    endpoint_hint: str
    matcher: Callable[[DefectFinding], bool]


SEEDED_DEFECTS: list[SeededDefectSpec] = [
    SeededDefectSpec(
        defect_code="DEF-01",
        title="UTC vs local timezone inconsistency in delivery timestamps",
        category="timezone_inconsistency",
        endpoint_hint="/api/v1/tracking/{tracking_number}",
        matcher=lambda f: f.category == "timezone_inconsistency" and "tracking" in f.endpoint,
    ),
    SeededDefectSpec(
        defect_code="DEF-02",
        title="Invalid delivery status transition accepted",
        category="state_transition",
        endpoint_hint="/api/v1/shipments/{shipment_id}/status",
        matcher=lambda f: f.category == "state_transition" and "/status" in f.endpoint,
    ),
    SeededDefectSpec(
        defect_code="DEF-03",
        title="Duplicate shipment creation on repeated Idempotency-Key",
        category="duplicate_idempotency",
        endpoint_hint="/api/v1/shipments",
        matcher=lambda f: f.category == "duplicate_idempotency" and "/shipments" in f.endpoint,
    ),
    SeededDefectSpec(
        defect_code="DEF-04",
        title="Missing downstream notification record despite 200 OK (+ OTel span error)",
        category="downstream_consistency",
        endpoint_hint="/api/v1/notifications/dispatch",
        matcher=lambda f: f.category == "downstream_consistency" and "notification" in f.endpoint,
    ),
    SeededDefectSpec(
        defect_code="DEF-05",
        title="Incorrect billing quote calculation",
        category="billing_calculation",
        endpoint_hint="/api/v1/billing/quote",
        matcher=lambda f: f.category == "billing_calculation" and "billing" in f.endpoint,
    ),
    SeededDefectSpec(
        defect_code="DEF-06",
        title="Geofencing boundary failure for coordinates outside radius",
        category="geofencing_boundary",
        endpoint_hint="/api/v1/geofences/check",
        matcher=lambda f: f.category == "geofencing_boundary" and "geofence" in f.endpoint,
    ),
    SeededDefectSpec(
        defect_code="DEF-07",
        title="API version header incompatibility (X-API-Version: 2025-01)",
        category="version_compatibility",
        endpoint_hint="/api/v1/shipments",
        matcher=lambda f: f.category == "version_compatibility" and "/shipments" in f.endpoint,
    ),
    SeededDefectSpec(
        defect_code="DEF-08",
        title="Gateway migration response parity mismatch (v1 vs v2 customs)",
        category="migration_parity",
        endpoint_hint="/api/v2/international/customs",
        matcher=lambda f: (f.category in ("migration_parity", "status_code")) and "customs" in f.endpoint,
    ),
    SeededDefectSpec(
        defect_code="DEF-09",
        title="Missing authorization enforcement (BOLA / BFLA)",
        category="authorization_bola_bfla",
        endpoint_hint="/api/v1/shipments/{shipment_id}/assign-driver",
        matcher=lambda f: f.category == "authorization_bola_bfla",
    ),
    SeededDefectSpec(
        defect_code="DEF-10",
        title="Invalid payload acceptance (negative weight / blank postal code)",
        category="invalid_payload_acceptance",
        endpoint_hint="/api/v1/shipments",
        matcher=lambda f: f.category == "invalid_payload_acceptance" and "/shipments" in f.endpoint,
    ),
    SeededDefectSpec(
        defect_code="DEF-11",
        title="Proof-of-delivery data persistence failure",
        category="data_persistence",
        endpoint_hint="/api/v1/shipments/{shipment_id}/pod",
        matcher=lambda f: (f.category in ("data_persistence", "downstream_consistency")) and "/pod" in f.endpoint,
    ),
    SeededDefectSpec(
        defect_code="DEF-12",
        title="Incorrect pagination offset & sorting order",
        category="pagination_sorting",
        endpoint_hint="/api/v1/shipments",
        matcher=lambda f: f.category == "pagination_sorting" and "/shipments" in f.endpoint,
    ),
    SeededDefectSpec(
        defect_code="DEF-13",
        title="Broken status query filtering",
        category="filtering",
        endpoint_hint="/api/v1/shipments",
        matcher=lambda f: f.category == "filtering" and "/shipments" in f.endpoint,
    ),
    SeededDefectSpec(
        defect_code="DEF-14",
        title="Response contract violates OpenAPI schema (weight_kg string, missing current_hub)",
        category="schema_mismatch",
        endpoint_hint="/api/v1/tracking/{tracking_number}",
        matcher=lambda f: f.category == "schema_mismatch" and "tracking" in f.endpoint,
    ),
    SeededDefectSpec(
        defect_code="DEF-15",
        title="Performance degradation under controlled concurrent load",
        category="performance",
        endpoint_hint="/api/v1/routes",
        matcher=lambda f: f.category == "performance" and "routes" in f.endpoint,
    ),
]
