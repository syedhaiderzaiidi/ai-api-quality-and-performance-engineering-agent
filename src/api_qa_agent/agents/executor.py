"""API Execution Agent: executes HTTP requests safely under policy, budgets, auth context, and OTel tracing."""

from __future__ import annotations

import time
import uuid
from typing import Any

import httpx

from api_qa_agent.core.memory import ExecutionMemory
from api_qa_agent.core.models import HttpExecutionRecord, RunConfig
from api_qa_agent.core.otel import OTelTraceCorrelator, generate_traceparent
from api_qa_agent.core.policy import (
    BudgetState,
    CancellationToken,
    PolicyViolationError,
    SafetyPolicy,
    SecretRedactor,
)
from api_qa_agent.core.tls import build_ssl_context


class APIExecutionAgent:
    """Executes authorized HTTP requests with auth context, dynamic extraction, OTel correlation, and redaction."""

    def __init__(
        self,
        run_id: str,
        config: RunConfig,
        policy: SafetyPolicy,
        budget: BudgetState,
        redactor: SecretRedactor,
        memory: ExecutionMemory,
        cancel_token: CancellationToken,
        correlator: OTelTraceCorrelator | None = None,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self.run_id = run_id
        self.config = config
        self.policy = policy
        self.budget = budget
        self.redactor = redactor
        self.memory = memory
        self.cancel_token = cancel_token
        self.correlator = correlator or OTelTraceCorrelator(
            telemetry_base_url=config.telemetry_base_url or config.target_base_url,
            client=http_client,
        )
        self._external_client = http_client

    async def authenticate_roles(self, login_path: str = "/api/v1/auth/login") -> dict[str, str]:
        """Authenticate configured credential roles and store redacted tokens in memory."""
        tokens: dict[str, str] = {}
        for role, creds in self.config.credentials.items():
            self.cancel_token.check()
            if creds.get("password"):
                self.redactor.register_secret(creds["password"])
            if creds.get("token"):
                self.redactor.register_secret(creds["token"])
                self.memory.tokens_by_role[role] = creds["token"]
                tokens[role] = creds["token"]
                continue

            rec = await self.execute_request(
                scenario_id=f"auth_{role}",
                scenario_name=f"Authenticate role '{role}'",
                method="POST",
                path=login_path,
                body=creds,
                role="anonymous",
                allow_repeat=True,
                fetch_traces=False,
            )
            # We need the raw token from login response; execute_request returns redacted body,
            # so perform auth via helper that captures token before redaction.
            if rec.status_code == 200 and role in self.memory.tokens_by_role:
                tokens[role] = self.memory.tokens_by_role[role]
        return tokens

    async def execute_request(
        self,
        scenario_id: str,
        scenario_name: str,
        method: str,
        path: str,
        headers: dict[str, str] | None = None,
        query_params: dict[str, Any] | None = None,
        body: Any = None,
        role: str = "default",
        base_url_override: str | None = None,
        allow_repeat: bool = False,
        fetch_traces: bool = True,
        destructive_hint: bool = False,
    ) -> HttpExecutionRecord:
        self.cancel_token.check()

        base = (base_url_override or self.config.target_base_url).rstrip("/")
        resolved_path = path if path.startswith("/") else f"/{path}"
        url = f"{base}{resolved_path}"

        # Enforce code-level safety policy BEFORE spending budget or touching network
        self.policy.check_request(
            method, url, destructive_hint=destructive_hint, is_auth_login=scenario_id.startswith("auth_")
        )

        req_headers = {"Accept": "application/json"}
        if headers:
            req_headers.update(headers)

        # Inject auth token if role is authenticated and Authorization not explicitly set
        if role != "anonymous" and "Authorization" not in req_headers and "authorization" not in req_headers:
            token = self.memory.tokens_by_role.get(role) or self.memory.tokens_by_role.get("default")
            if not token:
                # A throwaway account made to probe one specific check is never a stand-in identity.
                real_roles = {k: v for k, v in self.memory.tokens_by_role.items() if not k.startswith("probe_")}
                if real_roles:
                    token = next(iter(real_roles.values()))
            if token:
                req_headers["Authorization"] = f"Bearer {token}"

        # Track duplicate requests in compact memory
        sig = self.memory.request_signature(
            method,
            url + (f"?{sorted(query_params.items())}" if query_params else ""),
            body,
            {k: v for k, v in req_headers.items() if k.lower() in ("x-api-version", "idempotency-key", "authorization")},
        )
        self.memory.mark_or_detect_duplicate(sig, allow_repeat=allow_repeat)

        # Enforce request & time budget
        self.budget.consume_request()

        # Inject W3C traceparent for OpenTelemetry correlation
        trace_id, traceparent = generate_traceparent()
        req_headers["traceparent"] = traceparent

        await self.policy.rate_limiter.acquire()

        start = time.perf_counter()
        status_code = 0
        resp_headers: dict[str, str] = {}
        resp_body: Any = None
        error_msg: str | None = None

        async with self.policy.semaphore:
            try:
                if self._external_client is not None:
                    resp = await self._external_client.request(
                        method.upper(),
                        url,
                        headers=req_headers,
                        params=query_params,
                        json=body if body is not None else None,
                        timeout=15.0,
                    )
                else:
                    async with httpx.AsyncClient(timeout=15.0, verify=build_ssl_context()) as client:
                        resp = await client.request(
                            method.upper(),
                            url,
                            headers=req_headers,
                            params=query_params,
                            json=body if body is not None else None,
                        )
                status_code = resp.status_code
                resp_headers = dict(resp.headers)
                if resp.headers.get("x-trace-id"):
                    trace_id = resp.headers["x-trace-id"]
                try:
                    resp_body = resp.json()
                except Exception:
                    resp_body = resp.text[:4000] if resp.text else None
            except Exception as exc:
                error_msg = str(exc)

        latency_ms = round((time.perf_counter() - start) * 1000.0, 2)

        # Capture auth tokens cleanly before redaction if this was a login request
        if scenario_id.startswith("auth_") and status_code == 200 and isinstance(resp_body, dict):
            # Login endpoints name their token field differently across APIs
            # (access_token, accessToken, AccessToken, ...): compare case- and
            # separator-insensitively so camelCase APIs aren't silently missed.
            normalized_body = {
                k.lower().replace("_", ""): v for k, v in resp_body.items() if isinstance(k, str)
            }
            raw_token = None
            for alt_key in ("accesstoken", "authtoken", "token", "idtoken", "jwt"):
                if isinstance(normalized_body.get(alt_key), str):
                    raw_token = normalized_body[alt_key]
                    break
            if isinstance(raw_token, str):
                role_key = scenario_id.removeprefix("auth_")
                self.redactor.register_secret(raw_token)
                self.memory.tokens_by_role[role_key] = raw_token
                # A throwaway account made to probe one specific check (e.g. privilege escalation)
                # must never become every later scenario's implicit identity.
                if "default" not in self.memory.tokens_by_role and not role_key.startswith("probe_"):
                    self.memory.tokens_by_role["default"] = raw_token
                if isinstance(resp_body.get("tenant_id"), str):
                    self.memory.tenants_by_role[role_key] = resp_body["tenant_id"]

        # Extract dynamic resource IDs from successful responses
        if 200 <= status_code < 300:
            self.memory.extract_from_response(resp_body)

        # Fetch correlated OpenTelemetry spans when enabled
        otel_spans: list[dict[str, Any]] = []
        if fetch_traces and error_msg is None and trace_id:
            otel_spans = await self.correlator.fetch_trace_spans(trace_id)

        record = HttpExecutionRecord(
            id=f"exec_{uuid.uuid4().hex[:12]}",
            run_id=self.run_id,
            scenario_id=scenario_id,
            scenario_name=scenario_name,
            trace_id=trace_id,
            method=method.upper(),
            path=resolved_path,
            url=url,
            sanitized_request_headers=self.redactor.redact_headers(req_headers),
            sanitized_request_body=self.redactor.redact_data(body),
            status_code=status_code,
            sanitized_response_headers=self.redactor.redact_headers(resp_headers),
            sanitized_response_body=self.redactor.redact_data(resp_body),
            latency_ms=latency_ms,
            passed=(error_msg is None and status_code < 500),
            error=self.redactor.redact_text(error_msg) if error_msg else None,
            otel_spans=otel_spans,
        )
        return record

    async def safe_try_policy_blocked(self, method: str, url: str) -> str | None:
        """Utility to confirm policy enforcement without crashing."""
        try:
            self.policy.check_request(method, url)
            return None
        except PolicyViolationError as exc:
            return str(exc)
