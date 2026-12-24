"""Defect Investigation Agent: safe reproduction, deduplication, evidence classification, and reporting."""

from __future__ import annotations

import hashlib
import re
import uuid
from typing import Any, Awaitable, Callable

from api_qa_agent.core.models import (
    Classification,
    Confidence,
    DefectFinding,
    EvidenceStrength,
    ExpectationSource,
    HttpExecutionRecord,
    ReproductionStatus,
    Severity,
    ValidationCheckResult,
)
from api_qa_agent.providers.base import AIProvider, ProviderError
from api_qa_agent.providers.deterministic import DeterministicProvider


def _normalize_path_template(path: str) -> str:
    """Normalize concrete resource IDs into canonical path segments for accurate deduplication."""
    # Each pattern is anchored to the end of the path segment (a following "/" or
    # end of string) so a literal segment that merely starts with digits/hex, such
    # as "/2fa", is never partially replaced into something like "/{id}fa".
    p = re.sub(r"/SHP-[A-Z0-9]+(?=/|$)", "/{shipment_id}", path)
    p = re.sub(r"/SR\d{6,}(?=/|$)", "/{tracking_number}", p)
    p = re.sub(r"/[0-9a-f]{8,}(?=/|$)", "/{id}", p)
    p = re.sub(r"/\d+(?=/|$)", "/{id}", p)
    return p


class DefectInvestigationAgent:
    """Reproduces potential defects when safe, eliminates duplicates, classifies severity/confidence."""

    def __init__(self, run_id: str, environment: str, provider: AIProvider) -> None:
        self.run_id = run_id
        self.environment = environment
        self.provider = provider
        self._fallback = DeterministicProvider()
        self._by_fingerprint: dict[str, DefectFinding] = {}

    @property
    def findings(self) -> list[DefectFinding]:
        return list(self._by_fingerprint.values())

    @staticmethod
    def compute_fingerprint(method: str, path: str, category: str, check_name: str) -> str:
        norm_path = _normalize_path_template(path)
        raw = f"{method.upper()}|{norm_path}|{category}|{check_name}"
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]

    async def investigate_failure(
        self,
        record: HttpExecutionRecord,
        check: ValidationCheckResult,
        repro_fn: Callable[[], Awaitable[bool]] | None = None,
        safe_to_reproduce: bool = True,
        preconditions: list[str] | None = None,
        repro_steps: list[str] | None = None,
        extra_evidence: list[str] | None = None,
    ) -> DefectFinding:
        norm_path = _normalize_path_template(record.path)
        fp = self.compute_fingerprint(record.method, norm_path, check.category, check.check_name)

        # Deduplicate existing finding with same failure signature
        if fp in self._by_fingerprint:
            existing = self._by_fingerprint[fp]
            existing.occurrences += 1
            if check.details and check.details not in existing.supporting_evidence:
                existing.supporting_evidence.append(check.details)
            return existing

        # Step 1: Safe reproduction
        if not safe_to_reproduce:
            repro_status = ReproductionStatus.UNSAFE_TO_REPRODUCE
        elif repro_fn is not None:
            try:
                reproduced = await repro_fn()
                repro_status = ReproductionStatus.REPRODUCED if reproduced else ReproductionStatus.NOT_REPRODUCED
            except Exception:
                repro_status = ReproductionStatus.NOT_REPRODUCED
        else:
            repro_status = ReproductionStatus.REPRODUCED

        # Step 2: Deterministic classification (reproduction + strong/moderate evidence + explicit/invariant expectation)
        if (
            repro_status == ReproductionStatus.REPRODUCED
            and check.evidence_strength in (EvidenceStrength.STRONG, EvidenceStrength.MODERATE)
            and check.expectation_source in (ExpectationSource.EXPLICIT_SPEC, ExpectationSource.BUSINESS_INVARIANT)
        ):
            classification = Classification.CONFIRMED
            confidence = Confidence.HIGH if check.evidence_strength == EvidenceStrength.STRONG else Confidence.MEDIUM
        elif check.expectation_source == ExpectationSource.INFERRED:
            classification = Classification.NEEDS_CLARIFICATION
            confidence = Confidence.LOW
        else:
            classification = Classification.SUSPECTED
            confidence = Confidence.MEDIUM if repro_status == ReproductionStatus.REPRODUCED else Confidence.LOW

        # Step 3: Enrich business impact & suggested investigation (graceful fallback if live AI fails)
        evidence_list = [e for e in ([check.details] + (extra_evidence or [])) if e]
        if record.trace_id:
            evidence_list.append(f"OpenTelemetry trace_id: {record.trace_id}")

        business_impact = ""
        suggested_investigation = ""
        try:
            enriched = await self.provider.enrich_defect_analysis(
                endpoint=norm_path,
                method=record.method,
                category=check.category,
                expected=check.expected,
                actual=check.actual,
                evidence=evidence_list,
            )
            if isinstance(enriched.data, dict):
                business_impact = str(enriched.data.get("business_impact", ""))
                suggested_investigation = str(enriched.data.get("suggested_investigation", ""))
        except ProviderError:
            pass

        if not business_impact or not suggested_investigation:
            fb = await self._fallback.enrich_defect_analysis(
                endpoint=norm_path,
                method=record.method,
                category=check.category,
                expected=check.expected,
                actual=check.actual,
                evidence=evidence_list,
            )
            business_impact = business_impact or fb.data["business_impact"]
            suggested_investigation = suggested_investigation or fb.data["suggested_investigation"]

        title = self._build_title(record.method, norm_path, check)
        finding = DefectFinding(
            defect_id=f"BUG-{uuid.uuid4().hex[:8].upper()}",
            run_id=self.run_id,
            fingerprint=fp,
            title=title,
            category=check.category,
            owasp_category=check.owasp_category,
            severity=check.severity_hint,
            confidence=confidence,
            classification=classification,
            evidence_strength=check.evidence_strength,
            expectation_source=check.expectation_source,
            endpoint=norm_path,
            method=record.method,
            environment=self.environment,
            preconditions=preconditions or [f"Target API reachable at {self.environment} environment"],
            reproduction_steps=repro_steps
            or [
                f"Send {record.method} {record.path} with the sanitized request payload.",
                f"Observe HTTP {record.status_code} response and evaluate '{check.check_name}'.",
                f"Confirm actual behavior ({check.actual}) violates expected contract ({check.expected}).",
            ],
            sanitized_request={
                "method": record.method,
                "url": record.url,
                "headers": record.sanitized_request_headers,
                "body": record.sanitized_request_body,
            },
            sanitized_response={
                "status_code": record.status_code,
                "latency_ms": record.latency_ms,
                "headers": record.sanitized_response_headers,
                "body": record.sanitized_response_body,
            },
            expected_result=check.expected,
            actual_result=check.actual,
            business_impact=business_impact,
            supporting_evidence=evidence_list,
            reproduction_status=repro_status,
            suggested_investigation=suggested_investigation,
            trace_id=record.trace_id,
            occurrences=1,
        )
        self._by_fingerprint[fp] = finding
        return finding

    @staticmethod
    def _build_title(method: str, norm_path: str, check: ValidationCheckResult) -> str:
        label_map = {
            "timezone_inconsistency": "UTC vs Local Timezone Inconsistency",
            "state_transition": "Invalid Delivery State Transition Accepted",
            "duplicate_idempotency": "Duplicate Resource Created on Identical Idempotency-Key",
            "downstream_consistency": "Silent Downstream Failure Behind HTTP 2xx (OTel Trace Error)",
            "billing_calculation": "Billing Quote Line-Item Calculation Mismatch",
            "geofencing_boundary": "Geofencing Boundary Check False Positive",
            "version_compatibility": "API Version Header Backward Incompatibility",
            "migration_parity": "Gateway Migration Response Parity Mismatch",
            "authorization_bola_bfla": "Missing Authorization Enforcement (BOLA / BFLA)",
            "invalid_payload_acceptance": "Invalid Domain Payload Accepted",
            "data_persistence": "Read-After-Write Data Persistence Failure",
            "pagination_sorting": "Incorrect Pagination Offset / Sorting Order",
            "filtering": "Query Parameter Filtering Ignored",
            "schema_mismatch": "Response Contract Violates OpenAPI Schema",
            "performance": "Performance SLO Breach Under Controlled Load",
        }
        prefix = label_map.get(check.category, f"Validation Failure ({check.check_name})")
        return f"{prefix} on {method} {norm_path}"
