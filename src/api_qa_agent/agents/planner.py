"""Risk-Based Test Planning Agent: generates prioritized, schema-driven API test scenarios."""

from __future__ import annotations

import re
import uuid
from typing import Any

from api_qa_agent.core.models import EndpointSpec, TestingMode, TestScenario
from api_qa_agent.core.policy import changes_state_on_get

ADMIN_ONLY_RE = re.compile(r"\b(only\s+admins?|admins?[\s-]only|requires?\s+admin)", re.IGNORECASE)


def synthesize_value(prop_name: str, schema: dict[str, Any], memory_ids: dict[str, list[str]] | None = None) -> Any:
    """Synthesize realistic, valid synthetic test data directly from an OpenAPI JSON Schema."""
    memory_ids = memory_ids or {}
    if "examples" in schema and isinstance(schema["examples"], list) and schema["examples"]:
        return schema["examples"][0]
    if "example" in schema:
        return schema["example"]
    if "default" in schema and schema["default"] is not None:
        return schema["default"]
    if "enum" in schema and isinstance(schema["enum"], list) and schema["enum"]:
        return schema["enum"][0]

    # Handle anyOf (e.g., Pydantic Optional[T] -> [{"type": T}, {"type": "null"}])
    if "anyOf" in schema and isinstance(schema["anyOf"], list):
        non_null = [s for s in schema["anyOf"] if isinstance(s, dict) and s.get("type") != "null"]
        if non_null:
            return synthesize_value(prop_name, non_null[0], memory_ids)

    lower = prop_name.lower()
    if lower in memory_ids and memory_ids[lower]:
        return memory_ids[lower][0]

    stype = schema.get("type", "string")
    pattern = str(schema.get("pattern", ""))

    if stype == "string":
        if pattern.startswith("^(") and pattern.endswith(")$"):
            return pattern[2:-2].split("|")[0]
        if "email" in lower or "recipient" in lower and "name" not in lower:
            return "qa.synthetic@example.test"
        if "country" in lower:
            return "GB" if "destination" in lower else "US"
        if "postal" in lower or "zip" in lower:
            return "10001"
        if "hub" in lower:
            return "HUB-NYC"
        if "driver" in lower:
            return memory_ids.get("driver_id", ["DRV-101"])[0]
        if "shipment" in lower:
            return memory_ids.get("shipment_id", ["SHP-1001"])[0]
        if "hs_code" in lower:
            return "847130"
        if "street" in lower:
            return "120 Commerce Way"
        if "city" in lower:
            return "Newark"
        if "signature" in lower:
            return "J.Doe-QA"
        if "name" in lower or "signed_by" in lower:
            return "Synthetic QA User"
        if "channel" in lower:
            return "EMAIL"
        if "message" in lower:
            return "Automated synthetic API verification alert"
        min_len = int(schema.get("minLength", 3))
        return "synthetic_val" if min_len <= 13 else "x" * min_len

    if stype == "integer":
        minimum = schema.get("minimum", schema.get("exclusiveMinimum", 0))
        val = int(minimum) + 100 if "cents" in lower or "value" in lower else int(minimum) + 1
        return max(1, val)

    if stype == "number":
        if "lat" in lower:
            return 40.7200
        if "lon" in lower:
            return -74.0100
        if "weight" in lower:
            return 10.5
        minimum = schema.get("minimum", schema.get("exclusiveMinimum", 0))
        return float(minimum) + 5.0

    if stype == "boolean":
        return True

    if stype == "array":
        item_schema = schema.get("items", {"type": "string"})
        return [synthesize_value(prop_name.rstrip("s"), item_schema, memory_ids)]

    if stype == "object":
        return synthesize_payload(schema, memory_ids)

    return "synthetic"


def synthesize_payload(schema: dict[str, Any] | None, memory_ids: dict[str, list[str]] | None = None) -> dict[str, Any]:
    if not schema or not isinstance(schema, dict):
        return {}
    props = schema.get("properties", {})
    if not isinstance(props, dict):
        return {}
    required = set(schema.get("required", []))
    out: dict[str, Any] = {}
    for key, prop_schema in props.items():
        if isinstance(prop_schema, dict) and prop_schema.get("readOnly"):
            continue
        # A schema with no `required` list would otherwise yield `{}`, so send every documented property.
        if not required or key in required or key in (
            "destination_country",
            "origin_country",
            "service_level",
            "hub_code",
            "country",
            "channel",
        ):
            out[key] = synthesize_value(key, prop_schema if isinstance(prop_schema, dict) else {}, memory_ids)
    return out


class TestPlanningAgent:
    """Generates risk-prioritized test plans covering functional, contract, workflow, OWASP, and resilience tests."""

    def build_plan(
        self,
        endpoints: list[EndpointSpec],
        mode: TestingMode,
        memory_ids: dict[str, list[str]] | None = None,
        available_roles: list[str] | None = None,
        read_only: bool = False,
        allow_destructive: bool = False,
        focus_paths: list[str] | None = None,
        exclude_paths: list[str] | None = None,
    ) -> list[TestScenario]:
        from api_qa_agent.agents.customizations import endpoint_matches_filters

        scenarios: list[TestScenario] = []
        roles = available_roles or []
        has_auth = len(roles) > 0
        ep_by_path: dict[tuple[str, str], EndpointSpec] = {(e.method, e.path): e for e in endpoints}

        # Filter endpoints based on safety flags and user customizations
        eligible = [
            e
            for e in endpoints
            if not (read_only and e.method in ("POST", "PUT", "PATCH", "DELETE"))
            and not (e.is_destructive and not allow_destructive)
            and "auth/login" not in e.path.lower()
            and not (exclude_paths and endpoint_matches_filters(e.path, e.tags, exclude_paths))
        ]
        if focus_paths:
            focused = [e for e in eligible if endpoint_matches_filters(e.path, e.tags, focus_paths)]
            if focused:
                eligible = focused
        # Never probe a maintenance GET unless the user named it: it would wipe the data under test.
        eligible = [
            e
            for e in eligible
            if not (e.method == "GET" and changes_state_on_get(e.path))
            or (focus_paths and endpoint_matches_filters(e.path, e.tags, focus_paths))
        ]

        # Smoke mode: fast positive health + read probes
        if mode == TestingMode.SMOKE:
            for ep in eligible:
                if ep.method == "GET":
                    scenarios.append(self._positive_scenario(ep, memory_ids, has_auth=has_auth))
            return scenarios

        # 1. Positive baseline scenarios for every eligible endpoint (GET first to populate memory IDs!)
        ordered = sorted(eligible, key=lambda e: (0 if e.method == "GET" and "{" not in e.path else 1 if e.method == "GET" else 2, -e.risk_score))
        for ep in ordered:
            if mode == TestingMode.AUTH_AUTHZ and not ep.auth_required:
                continue
            scenarios.append(self._positive_scenario(ep, memory_ids, has_auth=has_auth))
        if not any("admin" in r.lower() for r in roles):
            self._allow_admin_refusals(scenarios, eligible)

        if mode == TestingMode.CONTRACT:
            return scenarios

        # 2. Authentication & Authorization (OWASP API1 BOLA, API2 Broken Auth, API5 BFLA)
        if mode in (TestingMode.EXPLORATORY, TestingMode.FULL_REGRESSION, TestingMode.AUTH_AUTHZ):
            scenarios.extend(self._auth_and_authz_scenarios(eligible, roles))
            scenarios.extend(self._object_ownership_scenarios(eligible, roles))
            scenarios.extend(self._privilege_escalation_scenarios(eligible))
            scenarios.extend(self._credential_enumeration_scenarios(eligible, roles))
            scenarios.extend(self._cross_user_password_change_scenarios(eligible, roles))
            scenarios.extend(self._weak_jwt_secret_scenarios(eligible, roles))

        if mode == TestingMode.AUTH_AUTHZ:
            return self._order(scenarios)

        # 3. Negative, Boundary, Missing Required Fields, Invalid Types, Invalid Identifiers
        if mode in (TestingMode.EXPLORATORY, TestingMode.FULL_REGRESSION):
            scenarios.extend(self._negative_and_boundary_scenarios(eligible, memory_ids, has_auth=has_auth))
            scenarios.extend(self._quote_injection_scenarios(eligible))

        # 4. Pagination, Sorting, Filtering, and API Version Compatibility
        if mode in (TestingMode.EXPLORATORY, TestingMode.FULL_REGRESSION):
            scenarios.extend(self._collection_and_version_scenarios(eligible))

        # 5. Domain-general invariants & stateful workflows (Idempotency, State Transitions, Persistence, Geo, Billing, v1/v2 Parity)
        if mode in (TestingMode.EXPLORATORY, TestingMode.FULL_REGRESSION, TestingMode.WORKFLOW):
            scenarios.extend(self._workflow_and_invariant_scenarios(eligible, ep_by_path, memory_ids))

        return self._order(scenarios)

    @staticmethod
    def _order(scenarios: list[TestScenario]) -> list[TestScenario]:
        """Highest priority first, but every kind of check gets one turn before any kind can use up the budget."""
        # Positive checks on `{param}` routes run after their peers, so list responses can supply real IDs.
        ranked = sorted(scenarios, key=lambda s: (s.priority, s.category == "positive" and "{" in s.path, -s.risk_score))
        # The list requests that supply IDs stay in front; first turns come straight after them.
        head = next(
            (i for i, s in enumerate(ranked) if s.priority > 1 or (s.category == "positive" and "{" in s.path)),
            len(ranked),
        )
        seen = {s.family for s in ranked[:head]} | {"positive"}
        first_turns: list[TestScenario] = []
        rest: list[TestScenario] = []
        for s in ranked[head:]:
            (rest if s.family in seen else first_turns).append(s)
            seen.add(s.family)
        return ranked[:head] + first_turns + rest

    def _positive_scenario(self, ep: EndpointSpec, memory_ids: dict[str, list[str]] | None, has_auth: bool = True) -> TestScenario:
        body = synthesize_payload(ep.request_schema, memory_ids) if ep.request_schema else None
        qparams: dict[str, Any] = {}
        for p in ep.parameters:
            if p.location == "query" and p.required:
                qparams[p.name] = synthesize_value(p.name, p.schema_def, memory_ids)
        expected = [int(k) for k in ep.response_schemas.keys() if k.isdigit() and 200 <= int(k) < 300]
        if not expected:
            expected = [201] if ep.method == "POST" else [204] if ep.method == "DELETE" else [200]
        # When running unauthenticated against a protected endpoint (or /me profile), 401/403 is valid enforcement
        if not has_auth and (ep.auth_required or ep.path.rstrip("/").endswith("/me")):
            expected = sorted(set(expected + [401, 403]))
        # Generic single-shot probes on stateful transition endpoints may legitimately return 409 Conflict
        if ep.method == "POST" and ep.path.rstrip("/").endswith("/status"):
            expected = sorted(set(expected + [409]))
        checks = ["status", "schema", "latency", "timestamps", "billing", "geofence", "otel"]
        return TestScenario(
            id=f"pos_{ep.method.lower()}_{re.sub(r'[^a-z0-9]+', '_', ep.path.lower()).strip('_')}",
            endpoint_id=ep.id,
            method=ep.method,
            path=ep.path,
            name=f"Positive contract & invariant check: {ep.method} {ep.path}",
            category="positive",
            priority=1 if ep.method == "GET" else 2,
            risk_score=ep.risk_score,
            rationale="Validate happy-path status, OpenAPI response schema, timestamps, invariants, and OTel traces.",
            query_params=qparams,
            body=body,
            expected_statuses=expected,
            validation_checks=checks,
        )

    def _allow_admin_refusals(self, scenarios: list[TestScenario], endpoints: list[EndpointSpec]) -> None:
        """A caller without the admin role being refused on an admin-only route is correct behaviour."""
        admin_only = {e.id for e in endpoints if ADMIN_ONLY_RE.search(f"{e.summary} {e.description}")}
        for sc in scenarios:
            if sc.endpoint_id in admin_only:
                sc.expected_statuses = sorted(set(sc.expected_statuses) | {401, 403})

    def _auth_and_authz_scenarios(self, endpoints: list[EndpointSpec], roles: list[str]) -> list[TestScenario]:
        out: list[TestScenario] = []
        # OWASP API2: Unauthenticated probe on protected endpoints (sample top 3 high-risk protected endpoints)
        protected = [e for e in endpoints if e.auth_required]
        for ep in protected[:3]:
            out.append(
                TestScenario(
                    id=f"auth_unauth_{ep.method.lower()}_{re.sub(r'[^a-z0-9]+', '_', ep.path.lower()).strip('_')}",
                    endpoint_id=ep.id,
                    method=ep.method,
                    path=ep.path,
                    name=f"OWASP API2 Unauthenticated access denied: {ep.method} {ep.path}",
                    category="auth_failure",
                    owasp_category="API2:2023 Broken Authentication",
                    priority=1,
                    risk_score=0.95,
                    role="anonymous",
                    expected_statuses=[401, 403],
                    validation_checks=["status"],
                    rationale="Protected endpoint must reject requests lacking valid credentials.",
                )
            )

        # OWASP API1 (BOLA) & API5 (BFLA) when a low-privilege role (e.g., customer) is configured
        low_priv_roles = [r for r in roles if "customer" in r.lower() or "user" in r.lower()]
        if low_priv_roles:
            low_role = low_priv_roles[0]
            # BOLA: read/update resource belonging to another tenant (resolved dynamically during execution)
            for ep in protected:
                # The check can only fill `{shipment_id}`; other routes use the ownership check.
                if ep.method == "GET" and "{shipment_id}" in ep.path and "auth" not in ep.path.lower():
                    out.append(
                        TestScenario(
                            id=f"owasp_bola_{re.sub(r'[^a-z0-9]+', '_', ep.path.lower()).strip('_')}",
                            endpoint_id=ep.id,
                            method=ep.method,
                            path=ep.path,
                            name=f"OWASP API1 BOLA cross-tenant isolation: {ep.method} {ep.path}",
                            category="authorization_bola_bfla",
                            owasp_category="API1:2023 Broken Object Level Authorization",
                            priority=1,
                            risk_score=0.98,
                            role=low_role,
                            expected_statuses=[403, 404],
                            validation_checks=["bola_cross_tenant"],
                            rationale="Low-privilege tenant token must not read objects owned by a different tenant.",
                        )
                    )
                    break
            # BFLA: invoke administrative/dispatcher endpoint with customer role
            for ep in protected:
                if ep.method == "POST" and any(k in ep.path.lower() for k in ("assign", "driver", "admin", "role")):
                    out.append(
                        TestScenario(
                            id=f"owasp_bfla_{re.sub(r'[^a-z0-9]+', '_', ep.path.lower()).strip('_')}",
                            endpoint_id=ep.id,
                            method=ep.method,
                            path=ep.path,
                            name=f"OWASP API5 BFLA privileged action denied for {low_role}: {ep.method} {ep.path}",
                            category="authorization_bola_bfla",
                            owasp_category="API5:2023 Broken Function Level Authorization",
                            priority=1,
                            risk_score=0.98,
                            role=low_role,
                            body=synthesize_payload(ep.request_schema),
                            expected_statuses=[403],
                            validation_checks=["status"],
                            rationale="Standard customer role must be denied access to privileged dispatch/admin operations.",
                        )
                    )
        return out

    def _privilege_escalation_scenarios(self, endpoints: list[EndpointSpec]) -> list[TestScenario]:
        """Self-registration must not let the caller grant themselves admin rights via an extra field."""
        me_path = next((e.path for e in endpoints if e.method == "GET" and e.path.rstrip("/").endswith("/me")), None)
        login = next((e for e in endpoints if e.method == "POST" and "login" in e.path.lower()), None)
        if not me_path or not login:
            return []
        out: list[TestScenario] = []
        for ep in endpoints:
            if ep.method != "POST" or not any(k in ep.path.lower() for k in ("register", "signup", "sign-up")):
                continue
            props = (ep.request_schema or {}).get("properties", {})
            if not isinstance(props, dict):
                continue
            out.append(
                TestScenario(
                    id=f"owasp_privesc_{re.sub(r'[^a-z0-9]+', '_', ep.path.lower()).strip('_')}",
                    endpoint_id=ep.id,
                    method="POST",
                    path=ep.path,
                    name=f"OWASP API6 mass assignment at registration: POST {ep.path}",
                    category="privilege_escalation",
                    owasp_category="API6:2023 Unrestricted Access to Sensitive Business Flows",
                    priority=2,
                    risk_score=0.9,
                    role="anonymous",
                    workflow_steps=[{"login_path": login.path, "me_path": me_path}],
                    validation_checks=["privilege_escalation"],
                    rationale="A field like 'admin' or 'role' sent at signup must not be honored unless documented.",
                )
            )
        return out

    def _weak_jwt_secret_scenarios(self, endpoints: list[EndpointSpec], roles: list[str]) -> list[TestScenario]:
        """A captured token must not be forgeable against a short list of famously weak signing keys."""
        if not roles:
            return []
        me_path = next((e.path for e in endpoints if e.method == "GET" and e.path.rstrip("/").endswith("/me")), None)
        if not me_path:
            return []
        return [
            TestScenario(
                id="owasp_weak_jwt_secret",
                endpoint_id=next(e.id for e in endpoints if e.path == me_path and e.method == "GET"),
                method="GET",
                path=me_path,
                name=f"OWASP API2 JWT signing key resists common weak secrets: GET {me_path}",
                category="weak_jwt_secret",
                owasp_category="API2:2023 Broken Authentication",
                priority=2,
                risk_score=0.9,
                role=roles[0],
                validation_checks=["weak_jwt_secret"],
                rationale="A token signed with a well-known default key lets anyone forge any identity.",
            )
        ]

    def _cross_user_password_change_scenarios(self, endpoints: list[EndpointSpec], roles: list[str]) -> list[TestScenario]:
        """One logged-in user must not be able to set a different user's password."""
        if len(roles) < 2:
            return []
        login = next((e for e in endpoints if e.method == "POST" and "login" in e.path.lower()), None)
        if not login:
            return []
        out: list[TestScenario] = []
        for ep in endpoints:
            match = re.fullmatch(r"[^{}]+/\{([^}]+)\}/[^{}]*password[^{}]*", ep.path, re.IGNORECASE)
            if ep.method not in ("PUT", "PATCH") or not ep.auth_required or not match:
                continue
            out.append(
                TestScenario(
                    id=f"owasp_takeover_{re.sub(r'[^a-z0-9]+', '_', ep.path.lower()).strip('_')}",
                    endpoint_id=ep.id,
                    method=ep.method,
                    path=ep.path,
                    name=f"OWASP API1 cross-user password change: {ep.method} {ep.path}",
                    category="account_takeover",
                    owasp_category="API1:2023 Broken Object Level Authorization",
                    priority=1,
                    risk_score=0.98,
                    role=roles[0],
                    workflow_steps=[{"other_role": roles[1], "login_path": login.path, "path_param": match.group(1)}],
                    validation_checks=["cross_user_password_change"],
                    rationale="A caller must not be able to set the password of an account that is not their own.",
                )
            )
        return out

    def _credential_enumeration_scenarios(self, endpoints: list[EndpointSpec], roles: list[str]) -> list[TestScenario]:
        """A failed login must not reveal whether the username it was given exists at all."""
        if not roles:
            return []
        login = next((e for e in endpoints if e.method == "POST" and "login" in e.path.lower()), None)
        if not login:
            return []
        return [
            TestScenario(
                id="owasp_credential_enum_login",
                endpoint_id=login.id,
                method="POST",
                path=login.path,
                name=f"OWASP API2 login response does not reveal valid usernames: POST {login.path}",
                category="credential_enumeration",
                owasp_category="API2:2023 Broken Authentication",
                priority=2,
                risk_score=0.8,
                role=roles[0],
                validation_checks=["credential_enumeration"],
                rationale="A wrong-password response and an unknown-username response must look the same.",
            )
        ]

    def _object_ownership_scenarios(self, endpoints: list[EndpointSpec], roles: list[str]) -> list[TestScenario]:
        """Protected `/collection/{id}` routes whose collection can be listed to find another user's object."""
        low_priv = [r for r in roles if "customer" in r.lower() or "user" in r.lower()]
        if not low_priv:
            return []
        listable = {e.path.rstrip("/") for e in endpoints if e.method == "GET" and "{" not in e.path}
        out: list[TestScenario] = []
        for ep in endpoints:
            match = re.fullmatch(r"([^{}]+)/\{([^}]+)\}", ep.path)
            # `{shipment_id}` routes are already covered by the tenant isolation scenario.
            if ep.method != "GET" or not ep.auth_required or not match or match.group(2) == "shipment_id":
                continue
            collection, param = match.group(1), match.group(2)
            if collection not in listable:
                continue
            out.append(
                TestScenario(
                    id=f"owasp_owner_{re.sub(r'[^a-z0-9]+', '_', ep.path.lower()).strip('_')}",
                    endpoint_id=ep.id,
                    method="GET",
                    path=ep.path,
                    name=f"OWASP API1 cross-user object access: GET {ep.path}",
                    category="authorization_bola_bfla",
                    owasp_category="API1:2023 Broken Object Level Authorization",
                    priority=2,
                    risk_score=0.97,
                    role=low_priv[0],
                    workflow_steps=[{"collection": collection, "param": param}],
                    validation_checks=["object_ownership"],
                    rationale="One user must not be able to read an object that belongs to another.",
                )
            )
        return out

    def _negative_and_boundary_scenarios(
        self, endpoints: list[EndpointSpec], memory_ids: dict[str, list[str]] | None, has_auth: bool = True
    ) -> list[TestScenario]:
        out: list[TestScenario] = []
        for ep in endpoints:
            # Invalid path identifier -> 404 (use non-existent integer for integer path params per OpenAPI schema)
            if ep.method == "GET" and "{" in ep.path:
                param_type_map = {p.name: p.schema_def.get("type", "string") for p in ep.parameters if p.location == "path"}
                bad_params = {
                    m: ("999999999" if param_type_map.get(m) == "integer" else "NONEXISTENT-ID-999999")
                    for m in re.findall(r"\{([^}]+)\}", ep.path)
                }
                out.append(
                    TestScenario(
                        id=f"neg_invalid_id_{re.sub(r'[^a-z0-9]+', '_', ep.path.lower()).strip('_')}",
                        endpoint_id=ep.id,
                        method="GET",
                        path=ep.path,
                        path_params=bad_params,
                        name=f"Negative invalid identifier returns 404: {ep.method} {ep.path}",
                        category="invalid_identifier",
                        priority=3,
                        risk_score=0.5,
                        # Without credentials a protected route refuses before it looks anything up.
                        expected_statuses=[401, 403, 404] if ep.auth_required and not has_auth else [404],
                        validation_checks=["status"],
                    )
                )

            if ep.method == "POST" and ep.request_schema and isinstance(ep.request_schema.get("properties"), dict):
                props = ep.request_schema["properties"]
                required = ep.request_schema.get("required", [])

                # Missing required field -> 400/422
                if required:
                    base = synthesize_payload(ep.request_schema, memory_ids)
                    base.pop(required[0], None)
                    out.append(
                        TestScenario(
                            id=f"neg_missing_{re.sub(r'[^a-z0-9]+', '_', ep.path.lower()).strip('_')}",
                            endpoint_id=ep.id,
                            method="POST",
                            path=ep.path,
                            name=f"Negative missing required field '{required[0]}': {ep.method} {ep.path}",
                            category="missing_required_field",
                            priority=3,
                            risk_score=0.6,
                            body=base,
                            expected_statuses=[400, 422],
                            validation_checks=["status"],
                        )
                    )

                # Invalid domain payload: negative weight/quantity/amount & empty postal/code string
                numeric_positive_keys = [
                    k for k, v in props.items()
                    if isinstance(v, dict)
                    and v.get("type") in ("number", "integer")
                    and any(tok in k.lower() for tok in ("weight", "amount", "price", "value", "quantity"))
                ]
                if numeric_positive_keys:
                    bad_body = synthesize_payload(ep.request_schema, memory_ids)
                    bad_body[numeric_positive_keys[0]] = -12.5
                    for pk in props:
                        if "postal" in pk.lower() or "zip" in pk.lower():
                            bad_body[pk] = ""
                    out.append(
                        TestScenario(
                            id=f"neg_invalid_domain_{re.sub(r'[^a-z0-9]+', '_', ep.path.lower()).strip('_')}",
                            endpoint_id=ep.id,
                            method="POST",
                            path=ep.path,
                            name=f"Negative domain validation (negative {numeric_positive_keys[0]} / empty postal): {ep.method} {ep.path}",
                            category="invalid_payload_acceptance",
                            priority=1,
                            risk_score=0.92,
                            body=bad_body,
                            expected_statuses=[400, 422],
                            validation_checks=["status"],
                            rationale="Domain quantities like weight/amount must reject negative values and blank required postal codes.",
                        )
                    )

                # Geofencing out-of-radius negative longitude boundary probe
                if "latitude" in props and "longitude" in props and "hub_code" in props:
                    geo_body = synthesize_payload(ep.request_schema, memory_ids)
                    geo_body["hub_code"] = "HUB-NYC"
                    geo_body["latitude"] = 34.0522
                    geo_body["longitude"] = -118.2437
                    out.append(
                        TestScenario(
                            id=f"bnd_geofence_outside_{re.sub(r'[^a-z0-9]+', '_', ep.path.lower()).strip('_')}",
                            endpoint_id=ep.id,
                            method="POST",
                            path=ep.path,
                            name=f"Boundary geofence outside radius check: {ep.method} {ep.path}",
                            category="geofencing_boundary",
                            priority=1,
                            risk_score=0.9,
                            body=geo_body,
                            expected_statuses=[200],
                            validation_checks=["status", "geofence"],
                            rationale="Coordinates thousands of km away (negative longitude) must evaluate inside_zone=false.",
                        )
                    )
        return out

    def _quote_injection_scenarios(self, endpoints: list[EndpointSpec]) -> list[TestScenario]:
        """One single-quote probe per free-text path or query parameter on read-only routes."""
        out: list[TestScenario] = []
        for ep in endpoints:
            if ep.method != "GET":
                continue
            for p in ep.parameters:
                if p.location not in ("path", "query") or p.schema_def.get("type", "string") != "string":
                    continue
                slug = re.sub(r"[^a-z0-9]+", "_", f"{ep.path}_{p.name}".lower()).strip("_")
                out.append(
                    TestScenario(
                        id=f"inj_quote_{slug}",
                        endpoint_id=ep.id,
                        method="GET",
                        path=ep.path,
                        name=f"Quote handling in {p.location} parameter '{p.name}': GET {ep.path}",
                        category="sql_injection",
                        priority=2,
                        risk_score=0.9,
                        workflow_steps=[{"param": p.name, "in": p.location}],
                        validation_checks=["quote_injection"],
                        rationale="A single quote in user input must not cause a server or database error.",
                    )
                )
        return out

    def _collection_and_version_scenarios(self, endpoints: list[EndpointSpec]) -> list[TestScenario]:
        out: list[TestScenario] = []
        for ep in endpoints:
            if ep.method != "GET":
                continue
            param_names = {p.name.lower() for p in ep.parameters}
            header_names = {p.name.lower() for p in ep.parameters if p.location == "header"}

            # Pagination & sorting workflow
            if {"page", "limit"}.issubset(param_names):
                out.append(
                    TestScenario(
                        id=f"col_pagination_sort_{re.sub(r'[^a-z0-9]+', '_', ep.path.lower()).strip('_')}",
                        endpoint_id=ep.id,
                        method="GET",
                        path=ep.path,
                        name=f"Pagination & sorting consistency: GET {ep.path}",
                        category="pagination_sorting",
                        priority=1,
                        risk_score=0.88,
                        validation_checks=["pagination_sorting"],
                        rationale="Page 1 and Page 2 must not overlap, total_pages must equal ceil(total/limit), and sort order must hold.",
                    )
                )

            # Filtering verification
            if "status" in param_names:
                status_param = next((p for p in ep.parameters if p.name.lower() == "status"), None)
                enum_vals = status_param.schema_def.get("enum") if status_param else None
                filter_val = enum_vals[0] if isinstance(enum_vals, list) and enum_vals else "DELIVERED"
                out.append(
                    TestScenario(
                        id=f"col_filter_status_{re.sub(r'[^a-z0-9]+', '_', ep.path.lower()).strip('_')}",
                        endpoint_id=ep.id,
                        method="GET",
                        path=ep.path,
                        name=f"Query filtering accuracy (status={filter_val}): GET {ep.path}",
                        category="filtering",
                        priority=1,
                        risk_score=0.88,
                        query_params={"status": filter_val},
                        expected_statuses=[200],
                        validation_checks=["status", "filtering_status"],
                        rationale="Every returned item must match the requested status filter.",
                    )
                )

            # API Version header backward compatibility
            if "x-api-version" in header_names:
                out.append(
                    TestScenario(
                        id=f"compat_version_{re.sub(r'[^a-z0-9]+', '_', ep.path.lower()).strip('_')}",
                        endpoint_id=ep.id,
                        method="GET",
                        path=ep.path,
                        name=f"API version backward compatibility (X-API-Version: 2025-01): GET {ep.path}",
                        category="version_compatibility",
                        priority=1,
                        risk_score=0.9,
                        headers={"X-API-Version": "2025-01"},
                        expected_statuses=[200],
                        validation_checks=["status"],
                        rationale="Supported legacy API version header must return 200 without crashing with 500.",
                    )
                )
        return out

    def _workflow_and_invariant_scenarios(
        self,
        endpoints: list[EndpointSpec],
        ep_by_path: dict[tuple[str, str], EndpointSpec],
        memory_ids: dict[str, list[str]] | None,
    ) -> list[TestScenario]:
        out: list[TestScenario] = []

        for ep in endpoints:
            header_names = {p.name.lower() for p in ep.parameters if p.location == "header"}

            # Idempotency check on POST endpoints accepting Idempotency-Key
            if ep.method == "POST" and "idempotency-key" in header_names:
                out.append(
                    TestScenario(
                        id=f"wf_idempotency_{re.sub(r'[^a-z0-9]+', '_', ep.path.lower()).strip('_')}",
                        endpoint_id=ep.id,
                        method="POST",
                        path=ep.path,
                        name=f"Idempotency duplicate-creation check: POST {ep.path}",
                        category="duplicate_idempotency",
                        priority=1,
                        risk_score=0.95,
                        body=synthesize_payload(ep.request_schema, memory_ids),
                        headers={"Idempotency-Key": f"idem-{uuid.uuid4().hex[:10]}"},
                        validation_checks=["idempotency"],
                        rationale="Repeating POST with identical Idempotency-Key must return the original resource ID.",
                    )
                )

            # State machine illegal transition check on */status POST endpoints
            if ep.method == "POST" and ep.path.rstrip("/").endswith("/status"):
                out.append(
                    TestScenario(
                        id=f"wf_state_transition_{re.sub(r'[^a-z0-9]+', '_', ep.path.lower()).strip('_')}",
                        endpoint_id=ep.id,
                        method="POST",
                        path=ep.path,
                        name=f"Invalid lifecycle state transition rejected: POST {ep.path}",
                        category="state_transition",
                        priority=1,
                        risk_score=0.94,
                        validation_checks=["state_transition"],
                        rationale="Delivered resource must reject reversal to IN_TRANSIT, and CREATED must reject direct jump to DELIVERED.",
                    )
                )

            # Read-after-write persistence on sub-resource POST (e.g. /pod)
            if ep.method == "POST" and ep.path.rstrip("/").endswith("/pod"):
                out.append(
                    TestScenario(
                        id="wf_pod_persistence",
                        endpoint_id=ep.id,
                        method="POST",
                        path=ep.path,
                        name=f"Read-after-write persistence verification: POST {ep.path}",
                        category="data_persistence",
                        priority=1,
                        risk_score=0.95,
                        body=synthesize_payload(ep.request_schema, memory_ids),
                        validation_checks=["pod_persistence"],
                        rationale="After POST .../pod succeeds, subsequent GET on parent resource must reflect pod_recorded=true.",
                    )
                )

            # Downstream record consistency on notification dispatch
            if ep.method == "POST" and "notification" in ep.path.lower():
                out.append(
                    TestScenario(
                        id="wf_notification_downstream",
                        endpoint_id=ep.id,
                        method="POST",
                        path=ep.path,
                        name=f"Downstream persistence & OTel trace verification: POST {ep.path}",
                        category="downstream_consistency",
                        priority=1,
                        risk_score=0.95,
                        body=synthesize_payload(ep.request_schema, memory_ids),
                        validation_checks=["notification_downstream", "otel"],
                        rationale="After dispatch returns 200 OK, notification must appear in GET notifications and OTel trace must have zero error spans.",
                    )
                )

            # Single-server v1 vs v2 versioned route parity check
            if ep.method == "POST" and "/v1/" in ep.path:
                v2_path = ep.path.replace("/v1/", "/v2/")
                if ("POST", v2_path) in ep_by_path:
                    out.append(
                        TestScenario(
                            id=f"wf_v1_v2_parity_{re.sub(r'[^a-z0-9]+', '_', ep.path.lower()).strip('_')}",
                            endpoint_id=ep.id,
                            method="POST",
                            path=ep.path,
                            name=f"Gateway v1 vs v2 response parity: {ep.path} <-> {v2_path}",
                            category="migration_parity",
                            priority=1,
                            risk_score=0.92,
                            body=synthesize_payload(ep.request_schema, memory_ids),
                            workflow_steps=[{"v2_path": v2_path}],
                            validation_checks=["v1_v2_parity"],
                            rationale="Equivalent v1 and v2 gateway routes must preserve status codes, required keys, and field types.",
                        )
                    )

            # Controlled concurrent latency baseline check on route listing
            if ep.method == "GET" and ep.path.rstrip("/").endswith("/routes"):
                out.append(
                    TestScenario(
                        id="wf_concurrent_load_routes",
                        endpoint_id=ep.id,
                        method="GET",
                        path=ep.path,
                        name=f"Controlled concurrent load SLO probe: GET {ep.path}",
                        category="performance",
                        priority=2,
                        risk_score=0.85,
                        validation_checks=["concurrent_latency_slo"],
                        rationale="Endpoint must maintain P95 latency <= 150ms under controlled concurrent burst (4 VUs).",
                    )
                )
        return out
