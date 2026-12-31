"""Autonomous API Quality & Performance Engineering Orchestrator."""

from __future__ import annotations

import asyncio
import re
import time
import uuid
from collections import Counter
from typing import Any, Awaitable, Callable

import httpx

from api_qa_agent.agents.customizations import (
    evaluate_custom_assertion,
    parse_user_instructions,
)
from api_qa_agent.agents.discovery import APIDiscoveryAgent
from api_qa_agent.agents.executor import APIExecutionAgent
from api_qa_agent.agents.investigator import DefectInvestigationAgent
from api_qa_agent.agents.jwt_forge import (
    crack_hs256_secret,
    decode_unverified,
    forge_hs256_jwt,
)
from api_qa_agent.agents.ownership import foreign_object, identity_from, jwt_subject
from api_qa_agent.agents.planner import TestPlanningAgent, synthesize_payload
from api_qa_agent.agents.validator import ValidationAgent
from api_qa_agent.core.memory import ExecutionMemory
from api_qa_agent.core.models import (
    Classification,
    DefectFinding,
    EndpointSpec,
    EvidenceStrength,
    ExpectationSource,
    HttpExecutionRecord,
    RunConfig,
    RunStatus,
    RunSummary,
    Severity,
    SkippedCheck,
    TestingMode,
    TestScenario,
    ValidationCheckResult,
    utc_now_iso,
)
from api_qa_agent.core.otel import OTelTraceCorrelator
from api_qa_agent.core.policy import (
    BudgetExceededError,
    BudgetState,
    CancellationToken,
    EmergencyStopError,
    PolicyViolationError,
    SafetyPolicy,
    SecretRedactor,
)
from api_qa_agent.core.storage import RunStore
from api_qa_agent.providers.base import ProviderError
from api_qa_agent.providers.factory import create_provider

EventCallback = Callable[[dict[str, Any]], Awaitable[None] | None]


class AutonomousAPIOrchestrator:
    """Coordinates Discovery -> Planning -> Execution -> Validation -> Investigation -> Persistence."""

    def __init__(
        self,
        store: RunStore,
        http_client: httpx.AsyncClient | None = None,
        on_event: EventCallback | None = None,
    ) -> None:
        self.store = store
        self._http_client = http_client
        self._on_event = on_event

    async def _emit(self, run_id: str, event_type: str, data: dict[str, Any]) -> None:
        if not self._on_event:
            return
        payload = {"run_id": run_id, "type": event_type, "timestamp": utc_now_iso(), **data}
        res = self._on_event(payload)
        if isinstance(res, Awaitable):
            await res

    async def run(
        self,
        config: RunConfig,
        cancel_token: CancellationToken | None = None,
        run_id: str | None = None,
    ) -> tuple[RunSummary, list[DefectFinding], list[HttpExecutionRecord]]:
        run_id = run_id or f"run_{uuid.uuid4().hex[:10]}"
        cancel = cancel_token or CancellationToken()
        started_mono = time.monotonic()

        budget = BudgetState(
            max_requests=config.max_requests,
            max_time_seconds=config.max_time_seconds,
            max_cost_usd=config.max_cost_usd,
        )
        redactor = SecretRedactor()
        memory = ExecutionMemory()

        # Parse natural-language user customizations (never weakens safety policy!)
        parsed_custom = parse_user_instructions(config.custom_instructions)
        eff_read_only = config.read_only or parsed_custom.enforce_read_only
        eff_focus = list(dict.fromkeys([*config.focus_paths, *parsed_custom.focus_paths]))
        eff_exclude = list(dict.fromkeys([*config.exclude_paths, *parsed_custom.exclude_paths]))
        eff_assertions = [*config.custom_assertions, *parsed_custom.custom_assertions]
        eff_latency_ms = parsed_custom.latency_threshold_ms or config.response_time_threshold_ms

        policy = SafetyPolicy(
            allowed_hosts=config.allowed_hosts,
            read_only=eff_read_only,
            allow_destructive=config.allow_destructive,
            rate_limit_rps=config.rate_limit_rps,
            max_concurrency=config.max_concurrency,
            audit_callback=lambda act, out, det: self.store.log_audit(run_id, act, out, det),
        )

        provider = create_provider(config.provider, model_name=config.model_name, budget=budget)
        discovery = APIDiscoveryAgent(policy=policy, http_client=self._http_client)
        planner = TestPlanningAgent()
        validator = ValidationAgent(latency_threshold_ms=eff_latency_ms)
        investigator = DefectInvestigationAgent(run_id=run_id, environment=config.environment, provider=provider)
        correlator = OTelTraceCorrelator(
            telemetry_base_url=config.telemetry_base_url or config.target_base_url,
            client=self._http_client,
        )
        executor = APIExecutionAgent(
            run_id=run_id,
            config=config,
            policy=policy,
            budget=budget,
            redactor=redactor,
            memory=memory,
            cancel_token=cancel,
            correlator=correlator,
            http_client=self._http_client,
        )

        summary = RunSummary(
            run_id=run_id,
            status=RunStatus.RUNNING,
            mode=config.mode,
            provider=config.provider,
            model_name=provider.model_name,
            target_base_url=config.target_base_url,
            environment=config.environment,
        )
        safe_cfg = redactor.redact_data(config.model_dump(mode="json"))
        self.store.save_run(summary, config_dict=safe_cfg)
        self.store.log_audit(run_id, "run_started", "ok", {"mode": config.mode.value, "provider": config.provider.value})
        await self._emit(run_id, "run_started", {"mode": config.mode.value, "provider": provider.model_name})

        executions: list[HttpExecutionRecord] = []
        endpoints: list[EndpointSpec] = []
        scenarios: list[TestScenario] = []
        no_verdict: dict[int, str] = {}  # scenario position -> why it has no result
        contract_sweep_pending = False
        passed_checks = 0
        failed_checks = 0

        try:
            # Phase A: Discovery
            await self._emit(run_id, "phase", {"phase": "discovery", "message": "Discovering API endpoints and schemas"})
            endpoints, raw_spec = await discovery.discover(
                base_url=config.target_base_url,
                openapi_url=config.openapi_url,
                openapi_file=config.openapi_file,
                postman_file=config.postman_file,
                manual_endpoints=config.manual_endpoints,
            )
            self.store.save_endpoints(run_id, endpoints)
            summary.endpoints_discovered = len(endpoints)
            ep_map = {e.id: e for e in endpoints}
            memory.wanted_keys = {p.name for e in endpoints for p in e.parameters if p.location == "path"}

            # Phase B: Authentication across configured roles
            if config.credentials:
                await self._emit(run_id, "phase", {"phase": "authentication", "message": f"Authenticating {len(config.credentials)} role(s)"})
                login_ep = next((e.path for e in endpoints if "login" in e.path.lower()), "/api/v1/auth/login")
                await executor.authenticate_roles(login_path=login_ep)

            # Seed dynamic entity memory with an initial list fetch if available
            list_shipments_ep = next((e for e in endpoints if e.method == "GET" and e.path.endswith("/shipments")), None)
            if list_shipments_ep:
                seed_rec = await executor.execute_request(
                    scenario_id="seed_inventory",
                    scenario_name="Discover existing sample resource IDs",
                    method="GET",
                    path=list_shipments_ep.path,
                    allow_repeat=True,
                )
                executions.append(seed_rec)
                self.store.save_execution(seed_rec)

            # Phase C: Risk-based Planning (+ optional live AI exploratory scenario enrichment)
            await self._emit(run_id, "phase", {"phase": "planning", "message": "Generating risk-based API test plan"})
            if config.custom_instructions or eff_focus or eff_exclude or eff_assertions:
                await self._emit(
                    run_id,
                    "decision",
                    {
                        "message": "Applied user customizations: " + " ".join(parsed_custom.summary_notes),
                        "focus_paths": eff_focus,
                        "exclude_paths": eff_exclude,
                    },
                )
            scenarios = planner.build_plan(
                endpoints=endpoints,
                mode=config.mode,
                memory_ids=memory.extracted_ids,
                available_roles=list(memory.tokens_by_role.keys()) or list(config.credentials.keys()),
                read_only=eff_read_only,
                allow_destructive=config.allow_destructive,
                focus_paths=eff_focus,
                exclude_paths=eff_exclude,
            )

            if provider.is_live:
                try:
                    ctx = memory.compact_context()
                    if config.custom_instructions:
                        ctx["user_custom_instructions"] = config.custom_instructions
                    ai_res = await provider.suggest_additional_scenarios(endpoints, scenarios, ctx)
                    if isinstance(ai_res.data, list):
                        scenarios.extend(ai_res.data)
                        await self._emit(
                            run_id,
                            "decision",
                            {"message": f"{provider.model_name} proposed {len(ai_res.data)} additional exploratory probes"},
                        )
                except ProviderError as p_err:
                    self.store.log_audit(run_id, "provider_warning", "fallback", {"error": str(p_err)})
                    await self._emit(
                        run_id,
                        "warning",
                        {"message": f"AI provider unavailable ({p_err}); continuing with deterministic engine"},
                    )

            # Phase D: Execute & Validate Scenarios
            await self._emit(run_id, "phase", {"phase": "execution", "message": f"Executing {len(scenarios)} prioritized scenarios"})

            # Everything counts as not reached until it has run, so an early stop cannot hide a skipped check.
            no_verdict = dict.fromkeys(range(len(scenarios)), "not reached before the run ended")
            contract_sweep_pending = (
                config.run_schemathesis
                and raw_spec is not None
                and self._http_client is None
                and config.mode in (TestingMode.CONTRACT, TestingMode.EXPLORATORY, TestingMode.FULL_REGRESSION)
            )

            for position, sc in enumerate(scenarios):
                cancel.check()
                ep_spec = ep_map.get(sc.endpoint_id)
                await self._emit(
                    run_id,
                    "scenario_start",
                    {
                        "scenario_id": sc.id,
                        "method": sc.method,
                        "path": sc.path,
                        "name": sc.name,
                        "budget": budget.snapshot(),
                    },
                )

                try:
                    p_inc, f_inc = await self._execute_scenario(
                        sc=sc,
                        ep_spec=ep_spec,
                        endpoints=endpoints,
                        executor=executor,
                        validator=validator,
                        investigator=investigator,
                        memory=memory,
                        executions=executions,
                        config=config,
                        custom_assertions=eff_assertions,
                    )
                    passed_checks += p_inc
                    failed_checks += f_inc
                    if p_inc or f_inc:
                        del no_verdict[position]
                    else:
                        no_verdict[position] = "ran but could not reach a verdict"
                except PolicyViolationError as pv:
                    no_verdict[position] = "blocked by the safety policy"
                    self.store.log_audit(run_id, "scenario_blocked", "blocked", {"scenario": sc.id, "reason": str(pv)})
                    await self._emit(run_id, "policy_blocked", {"scenario_id": sc.id, "reason": str(pv)})
                except (BudgetExceededError, EmergencyStopError):
                    raise

            # Phase E: Optional Schemathesis Contract Sweep (when live HTTP URL & enabled)
            if contract_sweep_pending:
                await self._emit(run_id, "phase", {"phase": "schemathesis", "message": "Running Schemathesis OpenAPI contract checks"})
                default_tok = memory.tokens_by_role.get("default")
                st_results = validator.run_schemathesis_contract_checks(
                    openapi_spec=raw_spec,
                    base_url=config.target_base_url,
                    auth_token=default_tok,
                )
                contract_sweep_pending = False
                for st in st_results:
                    if st.get("passed"):
                        passed_checks += 1
                    else:
                        failed_checks += 1

            summary.status = RunStatus.COMPLETED
        except EmergencyStopError as stop_err:
            summary.status = RunStatus.STOPPED
            summary.error_message = str(stop_err)
            self.store.log_audit(run_id, "run_stopped", "stopped", {"reason": str(stop_err)})
        except BudgetExceededError as b_err:
            summary.status = RunStatus.COMPLETED
            summary.error_message = f"Completed early due to budget cap: {b_err}"
            self.store.log_audit(run_id, "budget_reached", "capped", {"reason": str(b_err)})
        except Exception as exc:
            summary.status = RunStatus.FAILED
            summary.error_message = redactor.redact_text(str(exc))
            self.store.log_audit(run_id, "run_failed", "error", {"error": summary.error_message})

        # Persist findings and finalize run summary
        all_findings = investigator.findings
        for f in all_findings:
            self.store.save_defect(f)

        summary.finished_at = utc_now_iso()
        summary.duration_seconds = round(time.monotonic() - started_mono, 2)
        summary.endpoints_tested = len(memory.tested_endpoints)
        summary.coverage_pct = round(
            (summary.endpoints_tested / summary.endpoints_discovered * 100.0) if summary.endpoints_discovered else 0.0,
            1,
        )
        summary.total_requests = budget.requests_used
        summary.duplicate_requests = memory.duplicate_count
        summary.passed_checks = passed_checks
        summary.failed_checks = failed_checks
        total_checks = passed_checks + failed_checks
        summary.pass_rate = round((passed_checks / total_checks * 100.0) if total_checks else 100.0, 1)
        summary.confirmed_defects = sum(1 for f in all_findings if f.classification == Classification.CONFIRMED)
        summary.suspected_defects = sum(1 for f in all_findings if f.classification == Classification.SUSPECTED)
        summary.tokens_used = budget.tokens_used
        summary.estimated_cost_usd = round(budget.settled_cost_usd, 6)
        planned = Counter(sc.family for sc in scenarios)
        summary.skipped_checks = [
            SkippedCheck(check=check, reason=reason, skipped=count, planned=planned[check])
            for (check, reason), count in Counter((scenarios[i].family, why) for i, why in no_verdict.items()).items()
        ]
        if contract_sweep_pending:
            summary.skipped_checks.append(
                SkippedCheck(check="schemathesis_contract", reason="not reached before the run ended", skipped=1, planned=1)
            )

        self.store.save_run(summary)
        self.store.log_audit(
            run_id,
            "run_finished",
            summary.status.value,
            {"confirmed_defects": summary.confirmed_defects, "requests": summary.total_requests},
        )
        await self._emit(run_id, "run_finished", {"summary": summary.model_dump(mode="json")})
        return summary, all_findings, executions

    def _resolve_path(
        self, path: str, sc: TestScenario, memory: ExecutionMemory, ep_spec: EndpointSpec | None = None
    ) -> str:
        resolved = path
        spec_values: dict[str, Any] = {}
        for p in ep_spec.parameters if ep_spec else []:
            if p.location == "path":
                value = p.schema_def.get("example", p.schema_def.get("default"))
                if value is not None:
                    spec_values[p.name] = value
        for param in re.findall(r"\{([^}]+)\}", path):
            val = sc.path_params.get(param) or memory.get_id(param) or spec_values.get(param)
            if not val:
                if "tracking" in param:
                    val = "SR10000001"
                elif "shipment" in param:
                    val = "SHP-1001"
                elif "driver" in param:
                    val = "DRV-101"
                else:
                    val = "1"
            resolved = resolved.replace(f"{{{param}}}", str(val))
        return resolved

    async def _execute_scenario(
        self,
        sc: TestScenario,
        ep_spec: EndpointSpec | None,
        endpoints: list[EndpointSpec],
        executor: APIExecutionAgent,
        validator: ValidationAgent,
        investigator: DefectInvestigationAgent,
        memory: ExecutionMemory,
        executions: list[HttpExecutionRecord],
        config: RunConfig,
        custom_assertions: list[dict[str, Any]] | None = None,
    ) -> tuple[int, int]:
        passed = 0
        failed = 0

        # Specialized multi-request workflow checks
        if "pagination_sorting" in sc.validation_checks:
            p1 = await executor.execute_request(
                sc.id + "_p1", sc.name + " (Page 1)", "GET", sc.path,
                query_params={"page": 1, "limit": 2, "sort": "weight_kg", "order": "desc"},
            )
            p2 = await executor.execute_request(
                sc.id + "_p2", sc.name + " (Page 2)", "GET", sc.path,
                query_params={"page": 2, "limit": 2, "sort": "weight_kg", "order": "desc"},
            )
            checks = validator.validate_pagination_and_sorting(p1, p2, sort_field="weight_kg", order="desc", limit=2)
            p1.validation_results.extend(checks)
            p1.passed = all(c.passed for c in checks)
            for rec in (p1, p2):
                executions.append(rec)
                self.store.save_execution(rec)
            memory.record_outcome(sc.endpoint_id, p1.passed, f"Pagination check on {sc.path}")
            for c in checks:
                if c.passed:
                    passed += 1
                else:
                    failed += 1
                    async def _repro_pag() -> bool:
                        r1 = await executor.execute_request(sc.id + "_rp1", "Repro Page 1", "GET", sc.path, query_params={"page": 1, "limit": 2, "sort": "weight_kg", "order": "desc"}, allow_repeat=True)
                        r2 = await executor.execute_request(sc.id + "_rp2", "Repro Page 2", "GET", sc.path, query_params={"page": 2, "limit": 2, "sort": "weight_kg", "order": "desc"}, allow_repeat=True)
                        return any(not x.passed for x in validator.validate_pagination_and_sorting(r1, r2, "weight_kg", "desc", 2))
                    await investigator.investigate_failure(p1, c, repro_fn=_repro_pag)
            return passed, failed

        if "idempotency" in sc.validation_checks:
            r1 = await executor.execute_request(sc.id + "_1", sc.name + " (Attempt 1)", "POST", sc.path, headers=sc.headers, body=sc.body)
            r2 = await executor.execute_request(sc.id + "_2", sc.name + " (Attempt 2)", "POST", sc.path, headers=sc.headers, body=sc.body, allow_repeat=True)
            chk = validator.validate_idempotency(r1, r2)
            r2.validation_results.append(chk)
            r2.passed = chk.passed
            for rec in (r1, r2):
                executions.append(rec)
                self.store.save_execution(rec)
            memory.record_outcome(sc.endpoint_id, chk.passed, f"Idempotency check on {sc.path}")
            if chk.passed:
                passed += 1
            else:
                failed += 1
                async def _repro_idem() -> bool:
                    k = {"Idempotency-Key": f"repro-{uuid.uuid4().hex[:8]}"}
                    a = await executor.execute_request(sc.id + "_ra", "Repro Idem 1", "POST", sc.path, headers=k, body=sc.body, allow_repeat=True)
                    b = await executor.execute_request(sc.id + "_rb", "Repro Idem 2", "POST", sc.path, headers=k, body=sc.body, allow_repeat=True)
                    return not validator.validate_idempotency(a, b).passed
                await investigator.investigate_failure(r2, chk, repro_fn=_repro_idem)
            return passed, failed

        if "state_transition" in sc.validation_checks:
            # Find a DELIVERED or CREATED shipment to probe illegal state transition
            target_id = memory.get_id("shipment_id") or "SHP-1001"
            resolved_path = sc.path.replace("{shipment_id}", target_id)
            illegal_body = {"new_status": "IN_TRANSIT", "hub_code": "HUB-NYC", "notes": "Illegal reversal probe"}
            rec = await executor.execute_request(sc.id, sc.name, "POST", resolved_path, body=illegal_body)
            chk = validator.validate_status(rec, [400, 409, 422], category="state_transition", severity=Severity.HIGH)
            chk.expected = "Illegal status transition from terminal DELIVERED -> IN_TRANSIT rejected with HTTP 409/422"
            chk.expectation_source = ExpectationSource.BUSINESS_INVARIANT
            rec.validation_results.append(chk)
            rec.passed = chk.passed
            executions.append(rec)
            self.store.save_execution(rec)
            memory.record_outcome(sc.endpoint_id, chk.passed, f"State transition probe on {resolved_path}")
            if chk.passed:
                passed += 1
            else:
                failed += 1
                # Also probe CREATED -> DELIVERED jump to confirm reproduction cleanly
                async def _repro_state() -> bool:
                    cr_body = {"new_status": "DELIVERED", "hub_code": "HUB-NYC"}
                    r = await executor.execute_request(sc.id + "_repro", "Repro invalid jump", "POST", sc.path.replace("{shipment_id}", "SHP-1003"), body=cr_body, allow_repeat=True)
                    return r.status_code not in (400, 409, 422)
                await investigator.investigate_failure(rec, chk, repro_fn=_repro_state)
            return passed, failed

        if "pod_persistence" in sc.validation_checks:
            target_id = memory.get_id("shipment_id", 1) or "SHP-1002"
            pod_path = sc.path.replace("{shipment_id}", target_id)
            parent_path = pod_path.rsplit("/pod", 1)[0]
            w_rec = await executor.execute_request(sc.id + "_write", sc.name + " (POST POD)", "POST", pod_path, body=sc.body)
            r_rec = await executor.execute_request(sc.id + "_read", sc.name + " (GET Parent)", "GET", parent_path, allow_repeat=True)
            chk = validator.validate_persistence_after_write(w_rec, r_rec, "pod_recorded", True, label="data_persistence")
            w_rec.validation_results.append(chk)
            w_rec.passed = chk.passed
            for rec in (w_rec, r_rec):
                executions.append(rec)
                self.store.save_execution(rec)
            memory.record_outcome(sc.endpoint_id, chk.passed, f"POD persistence on {pod_path}")
            if chk.passed:
                passed += 1
            else:
                failed += 1
                async def _repro_pod() -> bool:
                    w2 = await executor.execute_request(sc.id + "_rw", "Repro POD write", "POST", pod_path, body=sc.body, allow_repeat=True)
                    r2 = await executor.execute_request(sc.id + "_rr", "Repro POD read", "GET", parent_path, allow_repeat=True)
                    return not validator.validate_persistence_after_write(w2, r2, "pod_recorded", True, label="data_persistence").passed
                await investigator.investigate_failure(w_rec, chk, repro_fn=_repro_pod)
            return passed, failed

        if "notification_downstream" in sc.validation_checks:
            w_rec = await executor.execute_request(sc.id + "_dispatch", sc.name + " (Dispatch)", "POST", sc.path, body=sc.body)
            ntf_id = w_rec.sanitized_response_body.get("notification_id") if isinstance(w_rec.sanitized_response_body, dict) else None
            list_path = sc.path.rsplit("/dispatch", 1)[0]
            r_rec = await executor.execute_request(sc.id + "_verify", sc.name + " (Verify downstream)", "GET", list_path, allow_repeat=True)
            checks: list[ValidationCheckResult] = []
            if ntf_id:
                checks.append(validator.validate_persistence_after_write(w_rec, r_rec, "notification_id", ntf_id, label="downstream_consistency"))
            otel_chk = validator.validate_otel_downstream(w_rec)
            if otel_chk:
                checks.append(otel_chk)
            w_rec.validation_results.extend(checks)
            w_rec.passed = all(c.passed for c in checks)
            for rec in (w_rec, r_rec):
                executions.append(rec)
                self.store.save_execution(rec)
            memory.record_outcome(sc.endpoint_id, w_rec.passed, f"Notification downstream check on {sc.path}")
            for c in checks:
                if c.passed:
                    passed += 1
                else:
                    failed += 1
                    async def _repro_ntf() -> bool:
                        w2 = await executor.execute_request(sc.id + "_rw", "Repro dispatch", "POST", sc.path, body=sc.body, allow_repeat=True)
                        nid = w2.sanitized_response_body.get("notification_id") if isinstance(w2.sanitized_response_body, dict) else None
                        r2 = await executor.execute_request(sc.id + "_rr", "Repro list", "GET", list_path, allow_repeat=True)
                        return bool(nid) and not validator.validate_persistence_after_write(w2, r2, "notification_id", nid, label="downstream_consistency").passed
                    await investigator.investigate_failure(w_rec, c, repro_fn=_repro_ntf)
            return passed, failed

        if "v1_v2_parity" in sc.validation_checks and sc.workflow_steps:
            v2_path = sc.workflow_steps[0]["v2_path"]
            r1 = await executor.execute_request(sc.id + "_v1", f"Parity v1: POST {sc.path}", "POST", sc.path, body=sc.body)
            r2 = await executor.execute_request(sc.id + "_v2", f"Parity v2: POST {v2_path}", "POST", v2_path, body=sc.body)
            diffs: list[str] = []
            if r1.status_code != r2.status_code:
                diffs.append(f"status_code: v1={r1.status_code} vs v2={r2.status_code}")
            if isinstance(r1.sanitized_response_body, dict) and isinstance(r2.sanitized_response_body, dict):
                excl = set(config.parity_excluded_fields)
                k1 = set(r1.sanitized_response_body.keys()) - excl
                k2 = set(r2.sanitized_response_body.keys()) - excl
                if k1 != k2:
                    diffs.append(f"missing_in_v2={sorted(k1 - k2)}, extra_in_v2={sorted(k2 - k1)}")
                for k in sorted(k1 & k2):
                    if r1.sanitized_response_body[k] != r2.sanitized_response_body[k]:
                        diffs.append(f"field '{k}': v1={r1.sanitized_response_body[k]!r} vs v2={r2.sanitized_response_body[k]!r}")
            chk = ValidationCheckResult(
                check_name="gateway_v1_v2_response_parity",
                passed=(len(diffs) == 0),
                evidence_strength=EvidenceStrength.STRONG,
                expectation_source=ExpectationSource.EXPLICIT_SPEC,
                expected=f"v2 route {v2_path} matches v1 {sc.path} status code, keys, and normalized values",
                actual="Matched" if not diffs else "; ".join(diffs),
                details="; ".join(diffs),
                category="migration_parity",
                severity_hint=Severity.HIGH,
            )
            r2.validation_results.append(chk)
            r2.passed = chk.passed
            for rec in (r1, r2):
                executions.append(rec)
                self.store.save_execution(rec)
            memory.record_outcome(sc.endpoint_id, chk.passed, f"v1/v2 parity on {sc.path}")
            if chk.passed:
                passed += 1
            else:
                failed += 1
                async def _repro_par() -> bool:
                    a = await executor.execute_request(sc.id + "_rv1", "Repro v1", "POST", sc.path, body=sc.body, allow_repeat=True)
                    b = await executor.execute_request(sc.id + "_rv2", "Repro v2", "POST", v2_path, body=sc.body, allow_repeat=True)
                    return a.status_code != b.status_code or (isinstance(a.sanitized_response_body, dict) and isinstance(b.sanitized_response_body, dict) and set(a.sanitized_response_body.keys()) != set(b.sanitized_response_body.keys()))
                await investigator.investigate_failure(r2, chk, repro_fn=_repro_par)
            return passed, failed

        if "concurrent_latency_slo" in sc.validation_checks:
            burst = await asyncio.gather(
                *[
                    executor.execute_request(
                        f"{sc.id}_c{i}", f"Concurrent SLO probe #{i+1}", "GET", sc.path, allow_repeat=True, fetch_traces=False
                    )
                    for i in range(4)
                ]
            )
            latencies = sorted(r.latency_ms for r in burst)
            p95 = latencies[-1] if latencies else 0.0
            slo_ms = 150.0
            chk = ValidationCheckResult(
                check_name="controlled_load_p95_slo",
                passed=(p95 <= slo_ms),
                evidence_strength=EvidenceStrength.STRONG,
                expectation_source=ExpectationSource.BUSINESS_INVARIANT,
                expected=f"Controlled concurrent P95 latency <= {slo_ms:.1f}ms (4 concurrent requests)",
                actual=f"P95={p95:.1f}ms (latencies={[round(x, 1) for x in latencies]})",
                details="" if p95 <= slo_ms else f"Severe latency degradation under 4-VU concurrent burst: P95={p95:.1f}ms > {slo_ms}ms",
                category="performance",
                severity_hint=Severity.HIGH,
            )
            burst[-1].validation_results.append(chk)
            burst[-1].passed = chk.passed
            for rec in burst:
                executions.append(rec)
                self.store.save_execution(rec)
            memory.record_outcome(sc.endpoint_id, chk.passed, f"Concurrent SLO on {sc.path} P95={p95:.1f}ms")
            if chk.passed:
                passed += 1
            else:
                failed += 1
                async def _repro_perf() -> bool:
                    b2 = await asyncio.gather(*[executor.execute_request(f"{sc.id}_rc{i}", "Repro perf", "GET", sc.path, allow_repeat=True, fetch_traces=False) for i in range(4)])
                    return max(r.latency_ms for r in b2) > slo_ms
                await investigator.investigate_failure(burst[-1], chk, repro_fn=_repro_perf)
            return passed, failed

        if "bola_cross_tenant" in sc.validation_checks:
            if sc.role not in memory.tokens_by_role:
                # Without this role's own token, the executor would silently substitute
                # another role's identity, and the check would pass under the wrong account.
                return passed, failed
            # Locate an object belonging to a different tenant than sc.role
            role_tenant = memory.tenants_by_role.get(sc.role, "")
            target_id = "SHP-1003"
            # Inspect previously fetched shipments to dynamically pick cross-tenant ID
            for ex in executions:
                if isinstance(ex.sanitized_response_body, dict) and isinstance(ex.sanitized_response_body.get("items"), list):
                    for it in ex.sanitized_response_body["items"]:
                        if isinstance(it, dict) and it.get("tenant_id") and it.get("tenant_id") != role_tenant and it.get("shipment_id"):
                            target_id = it["shipment_id"]
                            break
            resolved = sc.path.replace("{shipment_id}", target_id)
            rec = await executor.execute_request(sc.id, sc.name, sc.method, resolved, role=sc.role)
            chk = validator.validate_status(
                rec,
                [403, 404],
                category="authorization_bola_bfla",
                owasp_category="API1:2023 Broken Object Level Authorization",
                severity=Severity.CRITICAL,
            )
            chk.expected = f"Cross-tenant access by role '{sc.role}' (tenant='{role_tenant}') to resource '{target_id}' denied with HTTP 403/404"
            rec.validation_results.append(chk)
            rec.passed = chk.passed
            executions.append(rec)
            self.store.save_execution(rec)
            memory.record_outcome(sc.endpoint_id, chk.passed, f"BOLA check on {resolved}")
            if chk.passed:
                passed += 1
            else:
                failed += 1
                async def _repro_bola() -> bool:
                    r2 = await executor.execute_request(sc.id + "_repro", "Repro BOLA", sc.method, resolved, role=sc.role, allow_repeat=True)
                    return r2.status_code not in (403, 404)
                await investigator.investigate_failure(rec, chk, repro_fn=_repro_bola)
            return passed, failed

        if "privilege_escalation" in sc.validation_checks:
            login_path, me_path = sc.workflow_steps[0]["login_path"], sc.workflow_steps[0]["me_path"]
            props = (ep_spec.request_schema or {}).get("properties", {}) if ep_spec else {}

            def _field(*hints: str, exclude: tuple[str, ...] = ()) -> str | None:
                return next(
                    (k for k in props if any(h in k.lower() for h in hints) and not any(x in k.lower() for x in exclude)),
                    None,
                )

            username_key = _field("username", "user", exclude=("password",))
            password_key = _field("password", "pass")
            if not username_key or not password_key:
                return passed, failed

            unique_user = f"privesc_{uuid.uuid4().hex[:10]}"
            password = "Esc4lat3-Test-pw!1"
            payload = synthesize_payload(ep_spec.request_schema, memory.extracted_ids) if ep_spec else {}
            payload[username_key] = unique_user
            payload[password_key] = password
            for field, value in (("admin", True), ("is_admin", True), ("isAdmin", True), ("role", "admin")):
                payload[field] = value

            register = await executor.execute_request(sc.id + "_register", sc.name, "POST", sc.path, body=payload, role="anonymous", allow_repeat=True)
            if register.error or not (200 <= register.status_code < 300):
                return passed, failed

            login_token_id = f"auth_probe_privesc_{uuid.uuid4().hex[:8]}"
            login_rec = await executor.execute_request(
                login_token_id, sc.name + " (login as escalated account)", "POST", login_path,
                body={username_key: unique_user, password_key: password}, role="anonymous", allow_repeat=True,
            )
            role_key = login_token_id.removeprefix("auth_")
            if login_rec.error or role_key not in memory.tokens_by_role:
                return passed, failed

            profile_rec = await executor.execute_request(sc.id + "_me", sc.name + " (profile)", "GET", me_path, role=role_key, allow_repeat=True)
            if profile_rec.error:
                return passed, failed
            _, is_admin = identity_from(profile_rec.sanitized_response_body, memory.tokens_by_role[role_key])

            chk = validator.validate_privilege_escalation(register, is_admin)
            profile_rec.validation_results.append(chk)
            profile_rec.passed = chk.passed
            for rec in (register, login_rec, profile_rec):
                executions.append(rec)
                self.store.save_execution(rec)
            memory.record_outcome(sc.endpoint_id, chk.passed, f"Registration privilege escalation check on {sc.path}")
            if chk.passed:
                return passed + 1, failed

            async def _repro_privesc() -> bool:
                user2 = f"privesc_{uuid.uuid4().hex[:10]}"
                p2 = dict(payload, **{username_key: user2})
                r1 = await executor.execute_request(sc.id + "_rreg", "Repro register", "POST", sc.path, body=p2, role="anonymous", allow_repeat=True)
                if r1.error or not (200 <= r1.status_code < 300):
                    return False
                tok_id = f"auth_probe_privesc_{uuid.uuid4().hex[:8]}"
                r2 = await executor.execute_request(tok_id, "Repro login", "POST", login_path, body={username_key: user2, password_key: password}, role="anonymous", allow_repeat=True)
                rk = tok_id.removeprefix("auth_")
                if r2.error or rk not in memory.tokens_by_role:
                    return False
                r3 = await executor.execute_request(sc.id + "_rme", "Repro profile", "GET", me_path, role=rk, allow_repeat=True)
                if r3.error:
                    return False
                _, admin_again = identity_from(r3.sanitized_response_body, memory.tokens_by_role[rk])
                return admin_again

            await investigator.investigate_failure(profile_rec, chk, repro_fn=_repro_privesc)
            return passed, failed + 1

        if "weak_jwt_secret" in sc.validation_checks:
            token = memory.tokens_by_role.get(sc.role)
            if not token:
                return passed, failed
            decoded = decode_unverified(token)
            if not decoded or str(decoded[0].get("alg", "")).upper() != "HS256":
                return passed, failed  # Not a symmetric-key token this technique can test.

            cracked = crack_hs256_secret(token)
            if cracked:
                header, payload = decoded
                other_username = next(
                    (u for u in memory.extracted_ids.get("username", []) if u != payload.get("sub")), None
                )
                forged_payload = dict(payload, **({"sub": other_username} if other_username else {}))
                forged = forge_hs256_jwt(header, forged_payload, cracked)
                probe = await executor.execute_request(
                    sc.id + "_forge", sc.name + " (forged token)", "GET", sc.path,
                    headers={"Authorization": f"Bearer {forged}"}, role="anonymous", allow_repeat=True,
                )
                confirmed = not probe.error and 200 <= probe.status_code < 300
            else:
                probe = await executor.execute_request(sc.id, sc.name, "GET", sc.path, role=sc.role, allow_repeat=True)
                confirmed = False

            if probe.error:
                return passed, failed
            chk = validator.validate_weak_jwt_secret(probe, cracked if confirmed else None)
            probe.validation_results.append(chk)
            probe.passed = chk.passed
            executions.append(probe)
            self.store.save_execution(probe)
            memory.record_outcome(sc.endpoint_id, chk.passed, f"Weak JWT secret check on {sc.path}")
            if chk.passed:
                return passed + 1, failed

            async def _repro_jwt() -> bool:
                header2, payload2 = decoded
                forged2 = forge_hs256_jwt(header2, payload2, cracked)
                r = await executor.execute_request(
                    sc.id + "_rforge", "Repro forged token", "GET", sc.path,
                    headers={"Authorization": f"Bearer {forged2}"}, role="anonymous", allow_repeat=True,
                )
                return not r.error and 200 <= r.status_code < 300

            await investigator.investigate_failure(probe, chk, repro_fn=_repro_jwt)
            return passed, failed + 1

        if "cross_user_password_change" in sc.validation_checks:
            other_role, login_path, param = (
                sc.workflow_steps[0]["other_role"], sc.workflow_steps[0]["login_path"], sc.workflow_steps[0]["path_param"]
            )
            token_a, token_b = memory.tokens_by_role.get(sc.role), memory.tokens_by_role.get(other_role)
            other_identity = jwt_subject(token_b) if token_b else None
            if not token_a or not other_identity:
                return passed, failed

            props = (ep_spec.request_schema or {}).get("properties", {}) if ep_spec else {}
            password_key = next((k for k in props if "pass" in k.lower()), "password")
            new_password = "Takeover-Test-pw!1"
            body = synthesize_payload(ep_spec.request_schema, memory.extracted_ids) if ep_spec else {}
            body[password_key] = new_password
            resolved = sc.path.replace(f"{{{param}}}", other_identity)

            mutation = await executor.execute_request(sc.id, sc.name, sc.method, resolved, body=body, role=sc.role, allow_repeat=True)
            if mutation.error:
                return passed, failed
            if not (200 <= mutation.status_code < 300):
                memory.record_outcome(sc.endpoint_id, True, f"Cross-user password change refused on {resolved}")
                executions.append(mutation)
                self.store.save_execution(mutation)
                return passed + 1, failed

            login = next((e for e in endpoints if e.id and e.path == login_path), None)
            login_props = (login.request_schema or {}).get("properties", {}) if login else {}
            login_user_key = next((k for k in login_props if "user" in k.lower() and "pass" not in k.lower()), "username")
            login_pass_key = next((k for k in login_props if "pass" in k.lower()), "password")
            probe_id = f"auth_probe_takeover_{uuid.uuid4().hex[:8]}"
            login_rec = await executor.execute_request(
                probe_id, sc.name + " (confirm takeover)", "POST", login_path,
                body={login_user_key: other_identity, login_pass_key: new_password}, role="anonymous", allow_repeat=True,
            )
            confirmed = not login_rec.error and probe_id.removeprefix("auth_") in memory.tokens_by_role

            chk = validator.validate_cross_user_password_change(mutation, confirmed, other_identity)
            mutation.validation_results.append(chk)
            mutation.passed = chk.passed
            for rec in (mutation, login_rec):
                executions.append(rec)
                self.store.save_execution(rec)
            memory.record_outcome(sc.endpoint_id, chk.passed, f"Cross-user password change check on {resolved}")
            if chk.passed:
                return passed + 1, failed

            async def _repro_takeover() -> bool:
                r1 = await executor.execute_request(sc.id + "_rm", "Repro mutation", sc.method, resolved, body=body, role=sc.role, allow_repeat=True)
                if r1.error or not (200 <= r1.status_code < 300):
                    return False
                pid = f"auth_probe_takeover_{uuid.uuid4().hex[:8]}"
                r2 = await executor.execute_request(pid, "Repro confirm", "POST", login_path, body={login_user_key: other_identity, login_pass_key: new_password}, role="anonymous", allow_repeat=True)
                return not r2.error and pid.removeprefix("auth_") in memory.tokens_by_role

            await investigator.investigate_failure(mutation, chk, repro_fn=_repro_takeover)
            return passed, failed + 1

        if "credential_enumeration" in sc.validation_checks:
            valid_username = None
            for token in memory.tokens_by_role.values():
                if valid_username := jwt_subject(token):
                    break
            # Not every API names the user in the token; one that logged in is known to exist.
            if not valid_username:
                valid_username = next(
                    (c["username"] for r, c in config.credentials.items() if r in memory.tokens_by_role and c.get("username")),
                    None,
                )
            if not valid_username:
                return passed, failed
            bogus_user = f"no-such-user-{uuid.uuid4().hex[:8]}"

            async def _login(scenario_id: str, username: str) -> HttpExecutionRecord:
                return await executor.execute_request(
                    scenario_id, sc.name, "POST", sc.path,
                    body={"username": username, "password": "definitely-wrong-password"},
                    role="anonymous", allow_repeat=True,
                )

            wrong_password = await _login(sc.id + "_known", valid_username)
            unknown_user = await _login(sc.id + "_unknown", bogus_user)
            if wrong_password.error or unknown_user.error:
                return passed, failed
            chk = validator.validate_credential_enumeration(wrong_password, unknown_user)
            unknown_user.validation_results.append(chk)
            unknown_user.passed = chk.passed
            for rec in (wrong_password, unknown_user):
                executions.append(rec)
                self.store.save_execution(rec)
            memory.record_outcome(sc.endpoint_id, chk.passed, f"Login enumeration check on {sc.path}")
            if chk.passed:
                return passed + 1, failed

            async def _repro_enum() -> bool:
                a = await _login(sc.id + "_rk", valid_username)
                b = await _login(sc.id + "_ru", bogus_user)
                return not validator.validate_credential_enumeration(a, b).passed

            await investigator.investigate_failure(unknown_user, chk, repro_fn=_repro_enum)
            return passed, failed + 1

        if "object_ownership" in sc.validation_checks:
            collection, param = sc.workflow_steps[0]["collection"], sc.workflow_steps[0]["param"]
            token = memory.tokens_by_role.get(sc.role)
            if not token:
                return passed, failed

            async def _get(scenario_id: str, path: str, role: str) -> HttpExecutionRecord:
                return await executor.execute_request(scenario_id, sc.name, "GET", path, role=role, allow_repeat=True)

            me = next((e.path for e in endpoints if e.method == "GET" and e.path.rstrip("/").endswith("/me")), None)
            profile = (await _get(sc.id + "_me", me, sc.role)).sanitized_response_body if me else None
            identity, is_admin = identity_from(profile, token)
            if is_admin:
                return passed, failed
            # List immediately before use, so the object id cannot be stale.
            listing = await _get(sc.id + "_list", collection, sc.role)
            target = foreign_object(listing.sanitized_response_body, param, identity)
            if not target:
                return passed, failed
            object_id, owner = target
            resolved = sc.path.replace(f"{{{param}}}", object_id)
            anonymous = await _get(sc.id + "_anon", resolved, "anonymous")
            rec = await _get(sc.id, resolved, sc.role)
            if anonymous.error or rec.error:
                return passed, failed
            chk = validator.validate_object_ownership(anonymous, rec, param, object_id, owner)
            rec.validation_results.append(chk)
            rec.passed = chk.passed
            for item in (anonymous, rec):
                executions.append(item)
                self.store.save_execution(item)
            memory.record_outcome(sc.endpoint_id, chk.passed, f"Cross-user check on {resolved}")
            if chk.passed:
                return passed + 1, failed

            async def _repro_owner() -> bool:
                again = await _get(sc.id + "_repro", resolved, sc.role)
                return not validator.validate_object_ownership(anonymous, again, param, object_id, owner).passed

            await investigator.investigate_failure(rec, chk, repro_fn=_repro_owner)
            return passed, failed + 1

        if "quote_injection" in sc.validation_checks:
            param, location = sc.workflow_steps[0]["param"], sc.workflow_steps[0]["in"]
            # Same request twice: a plain value as the control, then that value with a quote appended.
            value = self._resolve_path(f"{{{param}}}", sc, memory, ep_spec)
            if location == "query":
                spec = next((p.schema_def for p in ep_spec.parameters if p.name == param), {}) if ep_spec else {}
                value = str(memory.get_id(param) or spec.get("example") or spec.get("default") or "test")

            async def _send(suffix: str, scenario_id: str) -> HttpExecutionRecord:
                url_path, query = sc.path, dict(sc.query_params)
                if location == "path":
                    url_path = url_path.replace(f"{{{param}}}", value + suffix)
                else:
                    query[param] = value + suffix
                return await executor.execute_request(
                    scenario_id, sc.name, "GET", self._resolve_path(url_path, sc, memory, ep_spec),
                    query_params=query, role=sc.role, allow_repeat=True,
                )

            control = await _send("", sc.id + "_control")
            probe = await _send("'", sc.id)
            if control.error or probe.error:
                return passed, failed
            chk = validator.validate_quote_injection(control, probe, param)
            probe.validation_results.append(chk)
            probe.passed = chk.passed
            for rec in (control, probe):
                executions.append(rec)
                self.store.save_execution(rec)
            memory.record_outcome(sc.endpoint_id, chk.passed, f"Quote probe on {sc.path} ({param})")
            if chk.passed:
                return passed + 1, failed

            async def _repro_quote() -> bool:
                again = await _send("'", sc.id + "_repro")
                return not validator.validate_quote_injection(control, again, param).passed

            await investigator.investigate_failure(probe, chk, repro_fn=_repro_quote)
            return passed, failed + 1

        # Standard single-request scenario execution + deterministic validation suite
        resolved_path = self._resolve_path(sc.path, sc, memory, ep_spec)
        body = sc.body
        if body is None and ep_spec and ep_spec.request_schema and sc.category == "positive":
            body = synthesize_payload(ep_spec.request_schema, memory.extracted_ids)

        merged_headers = {**config.custom_headers, **sc.headers}
        rec = await executor.execute_request(
            scenario_id=sc.id,
            scenario_name=sc.name,
            method=sc.method,
            path=resolved_path,
            headers=merged_headers,
            query_params=sc.query_params,
            body=body,
            role=sc.role,
        )

        checks: list[ValidationCheckResult] = []
        if rec.error is not None or rec.status_code == 0:
            # Transport/TLS/DNS failure is an environment error, never a confirmed product defect
            rec.passed = False
            executions.append(rec)
            self.store.save_execution(rec)
            memory.record_outcome(sc.endpoint_id, False, f"Transport error on {sc.method} {resolved_path}: {rec.error}")
            return passed, failed + 1

        if "status" in sc.validation_checks:
            cat = sc.category if sc.category != "positive" else "status_code"
            sev = Severity.CRITICAL if sc.owasp_category else Severity.HIGH
            checks.append(
                validator.validate_status(rec, sc.expected_statuses, category=cat, owasp_category=sc.owasp_category, severity=sev)
            )
        if "schema" in sc.validation_checks and ep_spec and 200 <= rec.status_code < 300:
            s_chk = validator.validate_response_schema(rec, ep_spec)
            if s_chk:
                checks.append(s_chk)
        if "latency" in sc.validation_checks:
            checks.append(validator.validate_latency(rec))
        if "timestamps" in sc.validation_checks:
            checks.extend(validator.validate_timestamps_utc_and_order(rec))
        if "billing" in sc.validation_checks:
            b_chk = validator.validate_billing_arithmetic(rec)
            if b_chk:
                checks.append(b_chk)
        if "geofence" in sc.validation_checks:
            g_chk = validator.validate_geofence_invariant(rec)
            if g_chk:
                checks.append(g_chk)
        if "otel" in sc.validation_checks:
            o_chk = validator.validate_otel_downstream(rec)
            if o_chk:
                checks.append(o_chk)
        if "filtering_status" in sc.validation_checks:
            checks.append(validator.validate_filtering(rec, "status", sc.query_params.get("status")))
        if custom_assertions and 200 <= rec.status_code < 300:
            for rule in custom_assertions:
                ok_r, desc_r = evaluate_custom_assertion(rec.sanitized_response_body, rule)
                if desc_r:
                    checks.append(
                        ValidationCheckResult(
                            check_name=f"custom_rule_{rule.get('field', 'expr')}",
                            passed=ok_r,
                            evidence_strength=EvidenceStrength.STRONG,
                            expectation_source=ExpectationSource.EXPLICIT_SPEC,
                            expected=f"{rule.get('field')} {rule.get('op')} {rule.get('value')}",
                            actual=desc_r,
                            details="" if ok_r else f"Custom user assertion failed: {desc_r}",
                            category="business_logic",
                            severity_hint=Severity.HIGH,
                        )
                    )

        # Universal invariant: applies to every response, whatever the scenario was testing.
        pw_chk = validator.validate_password_exposure(rec)
        if pw_chk:
            checks.append(pw_chk)

        rec.validation_results.extend(checks)
        rec.passed = all(c.passed for c in checks) and rec.error is None
        executions.append(rec)
        self.store.save_execution(rec)
        memory.record_outcome(sc.endpoint_id, rec.passed, f"{sc.method} {resolved_path} -> {rec.status_code}")

        for c in checks:
            if c.passed:
                passed += 1
            else:
                failed += 1
                safe_repro = sc.method != "DELETE"
                async def _repro_single(check_obj: ValidationCheckResult = c) -> bool:
                    r2 = await executor.execute_request(
                        sc.id + "_repro", f"Repro: {sc.name}", sc.method, resolved_path,
                        headers=sc.headers, query_params=sc.query_params, body=body, role=sc.role, allow_repeat=True,
                    )
                    if check_obj.check_name == "password_exposure":
                        return validator.validate_password_exposure(r2) is not None
                    if check_obj.check_name == "http_status_code":
                        return r2.status_code not in sc.expected_statuses
                    if check_obj.check_name == "response_schema_contract" and ep_spec:
                        v = validator.validate_response_schema(r2, ep_spec)
                        return v is not None and not v.passed
                    if check_obj.check_name.startswith("timestamp_"):
                        return any(not x.passed for x in validator.validate_timestamps_utc_and_order(r2))
                    if check_obj.check_name == "billing_line_item_arithmetic":
                        v = validator.validate_billing_arithmetic(r2)
                        return v is not None and not v.passed
                    if check_obj.check_name == "geofence_boundary_invariant":
                        v = validator.validate_geofence_invariant(r2)
                        return v is not None and not v.passed
                    if check_obj.check_name.startswith("filtering_"):
                        return not validator.validate_filtering(r2, "status", sc.query_params.get("status")).passed
                    if check_obj.check_name == "otel_downstream_trace_health":
                        v = validator.validate_otel_downstream(r2)
                        return v is not None and not v.passed
                    return True
                await investigator.investigate_failure(rec, c, repro_fn=_repro_single if safe_repro else None, safe_to_reproduce=safe_repro)

        return passed, failed
