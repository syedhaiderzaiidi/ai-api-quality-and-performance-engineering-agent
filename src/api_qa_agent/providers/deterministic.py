"""Zero-AI deterministic baseline provider ($0.00 cost, 100% reproducible)."""

from __future__ import annotations

from typing import Any

from api_qa_agent.core.models import EndpointSpec, ProviderKind, TestScenario
from api_qa_agent.core.policy import BudgetState
from api_qa_agent.providers.base import AIProvider, ProviderCallResult

IMPACT_TEMPLATES: dict[str, tuple[str, str]] = {
    "timezone_inconsistency": (
        "Timezone-naive or offset-shifted timestamps break SLA calculations, customer ETA displays, and cross-region audit logs.",
        "Standardize all API datetime serialization to timezone-aware UTC ISO-8601 ('Z') and enforce chronological invariants in unit tests.",
    ),
    "state_transition": (
        "Illegal lifecycle state transitions corrupt operational workflows, allowing skipped delivery stages or reopened completed records.",
        "Enforce an explicit finite-state machine transition table on the status update handler and return HTTP 409 Conflict on disallowed jumps.",
    ),
    "duplicate_idempotency": (
        "Retried client requests create duplicate shipments and duplicate customer charges.",
        "Persist Idempotency-Key hashes scoped by tenant with unique constraints and return the original resource on replays.",
    ),
    "downstream_consistency": (
        "API returns HTTP 2xx while downstream persistence or messaging fails silently, causing lost customer alerts and broken audit trails.",
        "Inspect correlated OpenTelemetry error spans, propagate downstream commit failures or implement a transactional outbox pattern.",
    ),
    "billing_calculation": (
        "Incorrect financial total calculations lead to direct revenue leakage or customer overbilling disputes.",
        "Reconcile total_cents deterministically as the exact integer sum of all minor-unit line items and add property-based billing tests.",
    ),
    "geofencing_boundary": (
        "False-positive geofence matches trigger premature arrival alerts and invalidate automated dispatch routing.",
        "Verify Haversine/polygon containment math across negative longitudes and boundary radii without sign/absolute-value shortcuts.",
    ),
    "version_compatibility": (
        "Legacy API version headers trigger unhandled server errors instead of backward-compatible serialization.",
        "Add versioned response serializers and contract tests covering all supported X-API-Version headers.",
    ),
    "migration_parity": (
        "Gateway or v2 migration alters field names, status codes, or numeric precision, breaking existing API consumers.",
        "Run oasdiff breaking-change checks in CI and preserve legacy field aliases/status codes behind a compatibility adapter.",
    ),
    "authorization_bola_bfla": (
        "Broken object-level or function-level authorization (OWASP API1/API5) exposes cross-tenant data and privileged actions to unauthorized users.",
        "Enforce tenant ownership checks on object lookups and strict RBAC role guards on privileged mutation endpoints.",
    ),
    "invalid_payload_acceptance": (
        "API accepts invalid domain values (e.g., negative weights or blank postal codes), corrupting downstream billing and fulfillment.",
        "Enforce strict Pydantic/JSON Schema bounds (gt=0, min_length>=1) and return HTTP 422 with field-level validation errors.",
    ),
    "data_persistence": (
        "Write endpoint reports 201 Created, but subsequent reads do not reflect the committed record, causing silent data loss.",
        "Audit write-behind/transaction commit paths and ensure read-after-write consistency before returning HTTP 2xx.",
    ),
    "pagination_sorting": (
        "Broken pagination offsets, duplicate items across pages, or ignored sort orders corrupt list views and batch integrations.",
        "Apply deterministic SQL/in-memory ORDER BY before slicing OFFSET/LIMIT and compute total_pages = ceil(total / limit).",
    ),
    "filtering": (
        "Query filters fail to restrict returned records, leaking unrelated statuses into operator dashboards and automated jobs.",
        "Ensure query filter predicates are applied prior to pagination and covered by negative filter assertions.",
    ),
    "schema_mismatch": (
        "Response payload violates published OpenAPI schema types or omits required fields, breaking typed SDKs and client deserializers.",
        "Validate response models against OpenAPI schema contracts in CI (Schemathesis) and avoid unvalidated raw JSON responses.",
    ),
    "performance": (
        "Endpoint latency degrades sharply under controlled concurrent load, breaching P95 SLO thresholds.",
        "Profile lock contention, database connection pooling, and N+1 queries using OpenTelemetry spans and k6 load tests.",
    ),
}


class DeterministicProvider(AIProvider):
    """Rule-based zero-cost baseline provider."""

    kind = ProviderKind.DETERMINISTIC
    is_live = False

    def __init__(self, model_name: str = "deterministic", budget: BudgetState | None = None) -> None:
        super().__init__(model_name="deterministic", budget=budget)

    async def suggest_additional_scenarios(
        self,
        endpoints: list[EndpointSpec],
        existing_scenarios: list[TestScenario],
        memory_context: dict[str, Any],
    ) -> ProviderCallResult:
        return ProviderCallResult(
            data=[],
            input_tokens=0,
            output_tokens=0,
            cost_usd=0.0,
            notes=["Deterministic baseline active: using full risk-based static & stateful scenario matrix."],
        )

    async def enrich_defect_analysis(
        self,
        endpoint: str,
        method: str,
        category: str,
        expected: str,
        actual: str,
        evidence: list[str],
    ) -> ProviderCallResult:
        impact, investigation = IMPACT_TEMPLATES.get(
            category,
            (
                f"API contract or invariant failure on {method} {endpoint} degrades client reliability and data integrity.",
                f"Reproduce {method} {endpoint} with the captured sanitized payload and inspect server handler validation and serialization.",
            ),
        )
        return ProviderCallResult(
            data={"business_impact": impact, "suggested_investigation": investigation},
            input_tokens=0,
            output_tokens=0,
            cost_usd=0.0,
        )
