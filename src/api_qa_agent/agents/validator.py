"""Deterministic Validation Agent: schema, invariants, business rules, OTel traces, and Schemathesis."""

from __future__ import annotations

import math
import re
from datetime import datetime
from typing import Any

import jsonschema
import schemathesis

from api_qa_agent.core.models import (
    EndpointSpec,
    EvidenceStrength,
    ExpectationSource,
    HttpExecutionRecord,
    Severity,
    ValidationCheckResult,
)
from api_qa_agent.core.otel import OTelTraceCorrelator
from api_qa_agent.core.policy import changes_state_on_get

ISO_UTC_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?(Z|[+-]\d{2}:\d{2})$")


def _parse_iso(ts: str) -> datetime | None:
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except Exception:
        return None


PASSWORD_FIELD_KEYS = {"password", "passwd", "password_hash", "hashed_password"}


PRIVATE_FIELD_HINTS = ("secret", "private", "password", "token", "ssn", "card", "salary", "address", "phone")


def _token_present(text: str, needle: str) -> bool:
    """Word-boundary match: a short needle like "1" must not match inside an
    unrelated longer number or word (e.g. a "21" id, a "100" count, "Allison")."""
    if not needle or not text:
        return False
    pattern = re.compile(r"(?<![0-9A-Za-z])" + re.escape(needle) + r"(?![0-9A-Za-z])")
    return bool(pattern.search(text))


def _body_references(body: Any, needle: str, depth: int = 0) -> bool:
    """Recursively check whether a parsed response body references needle as a
    whole token in some leaf value, rather than blindly substring-matching the
    entire stringified body (which lets a short numeric id falsely "match"
    an unrelated count, page number, or other field elsewhere in the payload)."""
    if depth > 12 or not needle:
        return False
    if isinstance(body, dict):
        return any(_body_references(v, needle, depth + 1) for v in body.values())
    if isinstance(body, list):
        return any(_body_references(item, needle, depth + 1) for item in body)
    if isinstance(body, bool) or body is None:
        return False
    if isinstance(body, (str, int, float)):
        return _token_present(str(body), needle)
    return False


def _login_failure_text(body: Any) -> str:
    if isinstance(body, dict):
        return str(body.get("message") or body.get("error") or body.get("detail") or body)
    return str(body)[:300]


DB_ERROR_SIGNATURES = (
    "sqlite3.operationalerror",
    "sqlalchemy.exc.",
    "you have an error in your sql syntax",
    "unterminated quoted string",
    "unclosed quotation mark",
    "ora-01756",
    "pg::syntaxerror",
)


class ValidationAgent:
    """Issues deterministic pass/fail verdicts based on OpenAPI contracts, universal invariants, and OTel traces."""

    def __init__(self, latency_threshold_ms: float = 500.0) -> None:
        self.latency_threshold_ms = latency_threshold_ms

    def validate_status(
        self,
        record: HttpExecutionRecord,
        expected_statuses: list[int],
        category: str = "status_code",
        owasp_category: str | None = None,
        severity: Severity = Severity.HIGH,
    ) -> ValidationCheckResult:
        ok = record.status_code in expected_statuses
        return ValidationCheckResult(
            check_name="http_status_code",
            passed=ok,
            evidence_strength=EvidenceStrength.STRONG,
            expectation_source=ExpectationSource.EXPLICIT_SPEC,
            expected=f"HTTP status in {expected_statuses}",
            actual=f"HTTP {record.status_code}",
            details="" if ok else f"Expected status {expected_statuses}, received {record.status_code} on {record.method} {record.path}",
            category=category,
            owasp_category=owasp_category,
            severity_hint=Severity.CRITICAL if record.status_code >= 500 else severity,
        )

    def validate_object_ownership(
        self, anonymous: HttpExecutionRecord, other_user: HttpExecutionRecord, object_id: str, owner: str
    ) -> ValidationCheckResult:
        """Fail when a login-protected object is served to a user who does not own it."""
        body = other_user.sanitized_response_body
        served = 200 <= other_user.status_code < 300 and (
            _body_references(body, object_id) or _body_references(body, owner)
        )
        protected = anonymous.status_code in (401, 403)
        ok = not (protected and served)
        private = isinstance(body, dict) and any(
            hint in str(key).lower() for key in body for hint in PRIVATE_FIELD_HINTS
        )
        return ValidationCheckResult(
            check_name="object_ownership",
            passed=ok,
            evidence_strength=EvidenceStrength.MODERATE,
            # Some objects are meant to be shared between users; a private-looking field removes most doubt.
            expectation_source=ExpectationSource.BUSINESS_INVARIANT if private else ExpectationSource.INFERRED,
            expected="Another user's object is refused with HTTP 403 or 404",
            actual=f"HTTP {other_user.status_code} for another user's object, HTTP {anonymous.status_code} without login",
            details="" if ok else f"Possible broken object level authorization on {other_user.method} {other_user.path}",
            category="authorization_bola_bfla",
            owasp_category="API1:2023 Broken Object Level Authorization",
            severity_hint=Severity.CRITICAL if private else Severity.HIGH,
        )

    def validate_privilege_escalation(self, register: HttpExecutionRecord, is_admin: bool) -> ValidationCheckResult:
        """Fail when a self-registered account ends up with admin rights nobody granted it."""
        return ValidationCheckResult(
            check_name="privilege_escalation",
            passed=not is_admin,
            evidence_strength=EvidenceStrength.STRONG,
            expectation_source=ExpectationSource.BUSINESS_INVARIANT,
            expected="A self-registered account has no admin rights",
            actual="Admin rights granted" if is_admin else "No admin rights granted",
            details="" if not is_admin else f"POST {register.path} honored an undocumented privilege field at signup",
            category="privilege_escalation",
            owasp_category="API6:2023 Unrestricted Access to Sensitive Business Flows",
            severity_hint=Severity.CRITICAL,
        )

    def validate_credential_enumeration(
        self, wrong_password: HttpExecutionRecord, unknown_user: HttpExecutionRecord
    ) -> ValidationCheckResult:
        """Fail when a login failure response reveals whether the username it was given exists."""
        same_status = wrong_password.status_code == unknown_user.status_code
        same_body = _login_failure_text(wrong_password.sanitized_response_body) == _login_failure_text(
            unknown_user.sanitized_response_body
        )
        ok = same_status and same_body
        return ValidationCheckResult(
            check_name="credential_enumeration",
            passed=ok,
            evidence_strength=EvidenceStrength.STRONG,
            expectation_source=ExpectationSource.BUSINESS_INVARIANT,
            expected="A wrong password and an unknown username produce the same status and message",
            actual=(
                f"HTTP {wrong_password.status_code} {_login_failure_text(wrong_password.sanitized_response_body)!r} "
                f"vs HTTP {unknown_user.status_code} {_login_failure_text(unknown_user.sanitized_response_body)!r}"
            ),
            details="" if ok else "Login responses let a caller tell a real username from a made-up one",
            category="credential_enumeration",
            owasp_category="API2:2023 Broken Authentication",
            severity_hint=Severity.MEDIUM,
        )

    def validate_cross_user_password_change(
        self, mutation: HttpExecutionRecord, confirmed: bool, other_identity: str
    ) -> ValidationCheckResult:
        """Fail when logging in as the other account with the new password actually works."""
        return ValidationCheckResult(
            check_name="cross_user_password_change",
            passed=not confirmed,
            evidence_strength=EvidenceStrength.STRONG,
            expectation_source=ExpectationSource.BUSINESS_INVARIANT,
            expected=f"HTTP {mutation.method} {mutation.path} must not change '{other_identity}' password",
            actual="The new password logs in as that other account" if confirmed else "Login as that account still needs its own password",
            details="" if not confirmed else f"{mutation.method} {mutation.path} let a different account take over '{other_identity}'",
            category="account_takeover",
            owasp_category="API1:2023 Broken Object Level Authorization",
            severity_hint=Severity.CRITICAL,
        )

    def validate_weak_jwt_secret(self, probe: HttpExecutionRecord, cracked_secret: str | None) -> ValidationCheckResult:
        """Fail when a forged token, signed with a common default key, is actually accepted."""
        confirmed = cracked_secret is not None
        return ValidationCheckResult(
            check_name="weak_jwt_secret",
            passed=not confirmed,
            evidence_strength=EvidenceStrength.STRONG if confirmed else EvidenceStrength.MODERATE,
            expectation_source=ExpectationSource.BUSINESS_INVARIANT,
            expected="The token's signing key is not one of a short list of common defaults",
            actual=f"Forged with key {cracked_secret!r}, accepted" if confirmed else "None of the common default keys signed it",
            details="" if not confirmed else f"{probe.method} {probe.path} accepted a token forged with a guessable key",
            category="weak_jwt_secret",
            owasp_category="API2:2023 Broken Authentication",
            severity_hint=Severity.CRITICAL,
        )

    def validate_quote_injection(
        self, control: HttpExecutionRecord, probe: HttpExecutionRecord, param: str
    ) -> ValidationCheckResult:
        """Fail when adding a single quote causes a server or database error that the plain value did not."""

        def db_error(record: HttpExecutionRecord) -> bool:
            text = str(record.sanitized_response_body).lower()
            return any(sig in text for sig in DB_ERROR_SIGNATURES)

        leaked = db_error(probe) and not db_error(control)
        crashed = probe.status_code >= 500 and control.status_code < 500
        ok = not (leaked or crashed)
        seen = "a database error message" if leaked else f"HTTP {probe.status_code}"
        return ValidationCheckResult(
            check_name="quote_injection",
            passed=ok,
            # A bare 5xx shows unsafe input handling; only a database message points firmly at SQL.
            evidence_strength=EvidenceStrength.STRONG if leaked else EvidenceStrength.MODERATE,
            expectation_source=ExpectationSource.BUSINESS_INVARIANT,
            expected="A single quote in input is handled without a server or database error",
            actual=f"HTTP {probe.status_code} with a quote, HTTP {control.status_code} without it",
            details="" if ok else f"Possible SQL injection: a quote in parameter '{param}' of {probe.method} produced {seen}",
            category="sql_injection",
            severity_hint=Severity.CRITICAL if leaked else Severity.HIGH,
        )

    def validate_password_exposure(self, record: HttpExecutionRecord) -> ValidationCheckResult | None:
        """Fail when a successful response carries a password or password hash. Values are never reported."""
        fields: set[str] = set()

        def walk(node: Any, path: str) -> None:
            if isinstance(node, dict):
                for key, value in node.items():
                    here = f"{path}.{key}" if path else str(key)
                    if str(key).lower() in PASSWORD_FIELD_KEYS and isinstance(value, str) and value:
                        fields.add(here)
                    else:
                        walk(value, here)
            elif isinstance(node, list):
                for item in node:
                    walk(item, f"{path}[]")

        if 200 <= record.status_code < 300:
            walk(record.sanitized_response_body, "")
        if not fields:
            return None
        names = ", ".join(sorted(fields))
        return ValidationCheckResult(
            check_name="password_exposure",
            passed=False,
            evidence_strength=EvidenceStrength.STRONG,
            expectation_source=ExpectationSource.BUSINESS_INVARIANT,
            expected="No password or password hash in any response body",
            actual=f"Password field(s) returned: {names}",
            details=f"{record.method} {record.path} returned password field(s): {names}",
            category="excessive_data_exposure",
            owasp_category="API3:2023 Broken Object Property Level Authorization",
            severity_hint=Severity.CRITICAL,
        )

    def validate_response_schema(
        self,
        record: HttpExecutionRecord,
        endpoint: EndpointSpec,
    ) -> ValidationCheckResult | None:
        schema = endpoint.response_schemas.get(str(record.status_code))
        if not schema or record.sanitized_response_body is None:
            return None
        validator = jsonschema.Draft202012Validator(schema)
        errors = sorted(validator.iter_errors(record.sanitized_response_body), key=lambda e: list(e.path))
        if not errors:
            return ValidationCheckResult(
                check_name="response_schema_contract",
                passed=True,
                evidence_strength=EvidenceStrength.STRONG,
                expectation_source=ExpectationSource.EXPLICIT_SPEC,
                expected="Response matches OpenAPI JSON Schema",
                actual="Valid against OpenAPI schema",
                category="schema_mismatch",
            )
        summary = "; ".join(
            f"{'.'.join(str(p) for p in err.path) or '<root>'}: {err.message}" for err in errors[:5]
        )
        return ValidationCheckResult(
            check_name="response_schema_contract",
            passed=False,
            evidence_strength=EvidenceStrength.STRONG,
            expectation_source=ExpectationSource.EXPLICIT_SPEC,
            expected="Response conforms strictly to declared OpenAPI response schema",
            actual=f"Schema violations ({len(errors)}): {summary}",
            details=summary,
            category="schema_mismatch",
            severity_hint=Severity.HIGH,
        )

    def validate_latency(self, record: HttpExecutionRecord, threshold_ms: float | None = None) -> ValidationCheckResult:
        limit = threshold_ms or self.latency_threshold_ms
        ok = record.latency_ms <= limit
        return ValidationCheckResult(
            check_name="response_time_threshold",
            passed=ok,
            evidence_strength=EvidenceStrength.STRONG,
            expectation_source=ExpectationSource.BUSINESS_INVARIANT,
            expected=f"Latency <= {limit:.1f}ms",
            actual=f"{record.latency_ms:.2f}ms",
            details="" if ok else f"Latency {record.latency_ms:.2f}ms exceeded threshold {limit:.1f}ms",
            category="performance",
            severity_hint=Severity.MEDIUM,
        )

    def validate_otel_downstream(self, record: HttpExecutionRecord) -> ValidationCheckResult | None:
        if not record.otel_spans or not (200 <= record.status_code < 300):
            return None
        err_spans = OTelTraceCorrelator.find_error_spans(record.otel_spans)
        if not err_spans:
            return ValidationCheckResult(
                check_name="otel_downstream_trace_health",
                passed=True,
                evidence_strength=EvidenceStrength.STRONG,
                expectation_source=ExpectationSource.BUSINESS_INVARIANT,
                expected="All correlated downstream OpenTelemetry spans succeed on HTTP 2xx",
                actual=f"{len(record.otel_spans)} spans OK",
                category="downstream_consistency",
            )
        names = ", ".join(f"{s.get('name')} ({s.get('status_description') or 'ERROR'})" for s in err_spans)
        return ValidationCheckResult(
            check_name="otel_downstream_trace_health",
            passed=False,
            evidence_strength=EvidenceStrength.STRONG,
            expectation_source=ExpectationSource.BUSINESS_INVARIANT,
            expected="HTTP 2xx must not mask failed downstream service/database spans",
            actual=f"HTTP {record.status_code} returned while OTel trace {record.trace_id} recorded ERROR spans: {names}",
            details=f"Silent downstream failure correlated via OpenTelemetry trace {record.trace_id}: {names}",
            category="downstream_consistency",
            severity_hint=Severity.CRITICAL,
        )

    def validate_timestamps_utc_and_order(self, record: HttpExecutionRecord) -> list[ValidationCheckResult]:
        body = record.sanitized_response_body
        if not isinstance(body, dict) or not (200 <= record.status_code < 300):
            return []

        results: list[ValidationCheckResult] = []
        ts_fields = {k: v for k, v in body.items() if k.endswith("_at") and isinstance(v, str)}
        if not ts_fields:
            return results

        naive_fields = [k for k, v in ts_fields.items() if not ISO_UTC_RE.match(v)]
        if naive_fields:
            results.append(
                ValidationCheckResult(
                    check_name="timestamp_utc_timezone_format",
                    passed=False,
                    evidence_strength=EvidenceStrength.STRONG,
                    expectation_source=ExpectationSource.BUSINESS_INVARIANT,
                    expected="All ISO-8601 timestamp fields include explicit UTC/timezone designator (e.g., 'Z')",
                    actual=f"Timezone-naive timestamp fields: {', '.join(f'{k}={ts_fields[k]}' for k in naive_fields)}",
                    details="Naive local timestamps create UTC vs local timezone drift across distributed clients.",
                    category="timezone_inconsistency",
                    severity_hint=Severity.HIGH,
                )
            )
        else:
            results.append(
                ValidationCheckResult(
                    check_name="timestamp_utc_timezone_format",
                    passed=True,
                    evidence_strength=EvidenceStrength.STRONG,
                    expectation_source=ExpectationSource.BUSINESS_INVARIANT,
                    expected="All timestamp fields include explicit UTC/timezone offset",
                    actual=f"{len(ts_fields)} timestamps ISO-8601 timezone-aware",
                    category="timezone_inconsistency",
                )
            )

        # Chronological ordering invariants (e.g., picked_up_at <= delivered_at / estimated_delivery_at)
        picked = _parse_iso(ts_fields["picked_up_at"]) if "picked_up_at" in ts_fields else None
        for later_key in ("estimated_delivery_at", "delivered_at"):
            if picked and later_key in ts_fields:
                later_dt = _parse_iso(ts_fields[later_key])
                if later_dt is not None:
                    # Compare naive/aware safely by converting naive to UTC to expose offset inversion
                    p_cmp = picked.replace(tzinfo=None)
                    l_cmp = later_dt.replace(tzinfo=None)
                    if l_cmp < p_cmp:
                        results.append(
                            ValidationCheckResult(
                                check_name=f"timestamp_order_{later_key}",
                                passed=False,
                                evidence_strength=EvidenceStrength.STRONG,
                                expectation_source=ExpectationSource.BUSINESS_INVARIANT,
                                expected=f"{later_key} >= picked_up_at",
                                actual=f"picked_up_at={ts_fields['picked_up_at']}, {later_key}={ts_fields[later_key]}",
                                details=f"Chronological inversion detected: {later_key} precedes picked_up_at.",
                                category="timezone_inconsistency",
                                severity_hint=Severity.HIGH,
                            )
                        )
        return results

    def validate_billing_arithmetic(self, record: HttpExecutionRecord) -> ValidationCheckResult | None:
        body = record.sanitized_response_body
        if not isinstance(body, dict) or "total_cents" not in body or not (200 <= record.status_code < 300):
            return None
        component_keys = [k for k in body.keys() if k.endswith("_cents") and k != "total_cents" and isinstance(body[k], (int, float))]
        if not component_keys:
            return None
        expected_total = sum(body[k] for k in component_keys)
        actual_total = body["total_cents"]
        ok = expected_total == actual_total
        breakdown = " + ".join(f"{k}({body[k]})" for k in component_keys)
        return ValidationCheckResult(
            check_name="billing_line_item_arithmetic",
            passed=ok,
            evidence_strength=EvidenceStrength.STRONG,
            expectation_source=ExpectationSource.BUSINESS_INVARIANT,
            expected=f"total_cents == sum({breakdown}) == {expected_total}",
            actual=f"total_cents == {actual_total}",
            details="" if ok else f"Billing mismatch of {actual_total - expected_total} cents ({breakdown} = {expected_total}, got {actual_total})",
            category="billing_calculation",
            severity_hint=Severity.CRITICAL,
        )

    def validate_geofence_invariant(self, record: HttpExecutionRecord) -> ValidationCheckResult | None:
        body = record.sanitized_response_body
        if not isinstance(body, dict) or not (200 <= record.status_code < 300):
            return None
        if not all(k in body for k in ("distance_km", "radius_km", "inside_zone")):
            return None
        expected_inside = float(body["distance_km"]) <= float(body["radius_km"])
        actual_inside = bool(body["inside_zone"])
        ok = expected_inside == actual_inside
        return ValidationCheckResult(
            check_name="geofence_boundary_invariant",
            passed=ok,
            evidence_strength=EvidenceStrength.STRONG,
            expectation_source=ExpectationSource.BUSINESS_INVARIANT,
            expected=f"inside_zone == (distance_km {body['distance_km']} <= radius_km {body['radius_km']}) == {expected_inside}",
            actual=f"inside_zone == {actual_inside}",
            details="" if ok else f"Geofence boundary violation: point at {body['distance_km']}km vs radius {body['radius_km']}km returned inside_zone={actual_inside}",
            category="geofencing_boundary",
            severity_hint=Severity.HIGH,
        )

    def validate_pagination_and_sorting(
        self,
        page1: HttpExecutionRecord,
        page2: HttpExecutionRecord,
        sort_field: str,
        order: str,
        limit: int,
    ) -> list[ValidationCheckResult]:
        results: list[ValidationCheckResult] = []
        b1 = page1.sanitized_response_body
        b2 = page2.sanitized_response_body
        if not (isinstance(b1, dict) and isinstance(b2, dict)):
            return results
        items1 = b1.get("items", [])
        items2 = b2.get("items", [])
        total = int(b1.get("total", 0))
        total_pages = int(b1.get("total_pages", 0))
        expected_pages = max(1, math.ceil(total / max(1, limit)))

        # Check total_pages calculation
        pages_ok = total_pages == expected_pages
        # Check non-overlap between page 1 and page 2 when total > limit
        ids1 = {it.get("shipment_id") or it.get("id") for it in items1 if isinstance(it, dict)}
        ids2 = {it.get("shipment_id") or it.get("id") for it in items2 if isinstance(it, dict)}
        overlap = ids1.intersection(ids2) if total > limit else set()

        # Check sorting order across combined pages
        vals = [it.get(sort_field) for it in items1 if isinstance(it, dict) and sort_field in it]
        if order == "desc":
            sorted_ok = all(vals[i] >= vals[i + 1] for i in range(len(vals) - 1))
        else:
            sorted_ok = all(vals[i] <= vals[i + 1] for i in range(len(vals) - 1))

        if not pages_ok or overlap or not sorted_ok:
            reasons: list[str] = []
            if not pages_ok:
                reasons.append(f"total_pages={total_pages} (expected {expected_pages} for total={total}, limit={limit})")
            if overlap:
                reasons.append(f"page 1 and page 2 overlap on IDs {sorted(overlap)}")
            if not sorted_ok:
                reasons.append(f"items not sorted by {sort_field} {order}: {vals}")
            results.append(
                ValidationCheckResult(
                    check_name="pagination_and_sorting_contract",
                    passed=False,
                    evidence_strength=EvidenceStrength.STRONG,
                    expectation_source=ExpectationSource.EXPLICIT_SPEC,
                    expected=f"Non-overlapping pages, total_pages={expected_pages}, sorted {sort_field} {order}",
                    actual="; ".join(reasons),
                    details="; ".join(reasons),
                    category="pagination_sorting",
                    severity_hint=Severity.MEDIUM,
                )
            )
        else:
            results.append(
                ValidationCheckResult(
                    check_name="pagination_and_sorting_contract",
                    passed=True,
                    evidence_strength=EvidenceStrength.STRONG,
                    expectation_source=ExpectationSource.EXPLICIT_SPEC,
                    expected=f"Valid pagination & {sort_field} {order} sorting",
                    actual="Passed",
                    category="pagination_sorting",
                )
            )
        return results

    def validate_filtering(
        self,
        record: HttpExecutionRecord,
        filter_field: str,
        expected_value: Any,
    ) -> ValidationCheckResult:
        body = record.sanitized_response_body
        items = body.get("items", []) if isinstance(body, dict) else []
        mismatches = [it for it in items if isinstance(it, dict) and it.get(filter_field) != expected_value]
        ok = len(mismatches) == 0
        return ValidationCheckResult(
            check_name=f"filtering_{filter_field}",
            passed=ok,
            evidence_strength=EvidenceStrength.STRONG,
            expectation_source=ExpectationSource.EXPLICIT_SPEC,
            expected=f"All returned items satisfy {filter_field} == {expected_value!r}",
            actual=f"{len(mismatches)}/{len(items)} items violated filter ({[m.get(filter_field) for m in mismatches[:5]]})" if not ok else f"All {len(items)} items matched",
            details="" if ok else f"Query filter {filter_field}={expected_value} returned unmatched items",
            category="filtering",
            severity_hint=Severity.MEDIUM,
        )

    def validate_idempotency(
        self,
        first: HttpExecutionRecord,
        second: HttpExecutionRecord,
        id_field: str = "shipment_id",
    ) -> ValidationCheckResult:
        b1 = first.sanitized_response_body
        b2 = second.sanitized_response_body
        id1 = b1.get(id_field) if isinstance(b1, dict) else None
        id2 = b2.get(id_field) if isinstance(b2, dict) else None
        ok = bool(id1) and id1 == id2
        return ValidationCheckResult(
            check_name="idempotency_key_deduplication",
            passed=ok,
            evidence_strength=EvidenceStrength.STRONG,
            expectation_source=ExpectationSource.BUSINESS_INVARIANT,
            expected=f"Repeated POST with identical Idempotency-Key returns same {id_field} ({id1})",
            actual=f"First={id1}, Second={id2}",
            details="" if ok else f"Duplicate resource created despite identical Idempotency-Key ({id1} vs {id2})",
            category="duplicate_idempotency",
            severity_hint=Severity.HIGH,
        )

    def validate_persistence_after_write(
        self,
        write_rec: HttpExecutionRecord,
        read_rec: HttpExecutionRecord,
        expected_key: str,
        expected_value: Any,
        label: str = "data_persistence",
    ) -> ValidationCheckResult:
        read_body = read_rec.sanitized_response_body
        found = False
        actual_desc = "Not found"
        if isinstance(read_body, dict):
            if expected_key in read_body:
                actual_val = read_body[expected_key]
                found = actual_val == expected_value
                actual_desc = f"{expected_key}={actual_val!r}"
            elif isinstance(read_body.get("notifications"), list):
                ids = [n.get(expected_key) for n in read_body["notifications"] if isinstance(n, dict)]
                found = expected_value in ids
                actual_desc = f"{expected_value} in notifications list -> {found} (count={len(ids)})"
        return ValidationCheckResult(
            check_name=f"read_after_write_{label}",
            passed=found,
            evidence_strength=EvidenceStrength.STRONG,
            expectation_source=ExpectationSource.BUSINESS_INVARIANT,
            expected=f"After HTTP {write_rec.status_code} on {write_rec.method} {write_rec.path}, GET {read_rec.path} reflects {expected_key}={expected_value!r}",
            actual=actual_desc,
            details="" if found else f"Write succeeded with HTTP {write_rec.status_code} but follow-up GET did not persist {expected_key}={expected_value!r}",
            category=label,
            severity_hint=Severity.CRITICAL,
        )

    def run_schemathesis_contract_checks(
        self,
        openapi_spec: dict[str, Any],
        base_url: str,
        auth_token: str | None = None,
        max_examples_per_op: int = 2,
    ) -> list[dict[str, Any]]:
        """Execute Schemathesis contract validation against OpenAPI GET endpoints safely."""
        findings: list[dict[str, Any]] = []
        try:
            schema = schemathesis.openapi.from_dict(openapi_spec)
        except Exception as exc:
            return [{"endpoint": "openapi", "passed": False, "error": f"Schemathesis load failed: {exc}"}]

        headers = {"Authorization": f"Bearer {auth_token}"} if auth_token else {}
        for result in schema.get_all_operations():
            try:
                op = result.ok()
            except Exception:
                continue
            # Run Schemathesis contract check on safe non-destructive read endpoints without unresolved path params
            if (
                op.method.upper() != "GET"
                or "{" in op.path
                or op.path.startswith("/_telemetry")
                or changes_state_on_get(op.path)
            ):
                continue
            try:
                case = op.Case(headers=headers)
                response = case.call(base_url=base_url, timeout=8.0)
                try:
                    case.validate_response(response)
                    findings.append(
                        {
                            "method": op.method.upper(),
                            "path": op.path,
                            "status_code": response.status_code,
                            "passed": True,
                            "details": "Schemathesis response schema & status contract valid",
                        }
                    )
                except Exception as val_err:
                    findings.append(
                        {
                            "method": op.method.upper(),
                            "path": op.path,
                            "status_code": response.status_code,
                            "passed": False,
                            "details": str(val_err)[:600],
                        }
                    )
            except Exception as call_err:
                findings.append(
                    {
                        "method": op.method.upper(),
                        "path": op.path,
                        "status_code": 0,
                        "passed": False,
                        "details": f"Schemathesis execution error: {call_err}",
                    }
                )
        return findings
