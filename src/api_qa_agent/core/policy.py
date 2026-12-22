"""Code-enforced security policy, secret redaction, rate limiting, emergency stop, and budget ledger."""

from __future__ import annotations

import asyncio
import copy
import re
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable
from urllib.parse import urlparse


class PolicyViolationError(RuntimeError):
    """Raised when a request violates host allowlist, read-only, or destructive policy."""


class BudgetExceededError(RuntimeError):
    """Raised when request, time, or cost budget is exhausted."""


class EmergencyStopError(RuntimeError):
    """Raised when the run is halted via emergency stop."""


SENSITIVE_HEADER_KEYS = {
    "authorization",
    "proxy-authorization",
    "cookie",
    "set-cookie",
    "x-api-key",
    "api-key",
    "x-auth-token",
    "x-access-token",
}

SENSITIVE_FIELD_KEYS = {
    "password",
    "passwd",
    "password_hash",
    "hashed_password",
    "secret",
    "access_token",
    "refresh_token",
    "api_key",
    "apikey",
    "token",
    "client_secret",
    "private_key",
}

TOKEN_PATTERNS = [
    re.compile(r"Bearer\s+[A-Za-z0-9\-._~+/=|]+", re.IGNORECASE),
    re.compile(r"sr_[A-Za-z0-9@._\-|]+"),
    re.compile(r"sk-[A-Za-z0-9_\-]{16,}"),
    re.compile(r"AIza[A-Za-z0-9_\-]{20,}"),
    re.compile(r"eyJ[A-Za-z0-9_\-]+\.eyJ[A-Za-z0-9_\-]+\.[A-Za-z0-9_\-]+"),
]


class SecretRedactor:
    """Redacts credentials, tokens, and sensitive fields from headers, payloads, and logs."""

    def __init__(self, explicit_secrets: list[str] | None = None) -> None:
        self._explicit: list[str] = [s for s in (explicit_secrets or []) if s and len(s) >= 4]

    def register_secret(self, secret: str) -> None:
        if secret and len(secret) >= 4 and secret not in self._explicit:
            self._explicit.append(secret)

    def redact_text(self, text: str) -> str:
        result = text
        for secret in self._explicit:
            result = result.replace(secret, "[REDACTED]")
        for pat in TOKEN_PATTERNS:
            result = pat.sub("[REDACTED_TOKEN]", result)
        return result

    def redact_headers(self, headers: dict[str, Any]) -> dict[str, str]:
        sanitized: dict[str, str] = {}
        for k, v in headers.items():
            if k.lower() in SENSITIVE_HEADER_KEYS:
                sanitized[k] = "[REDACTED]"
            else:
                sanitized[k] = self.redact_text(str(v))
        return sanitized

    def redact_data(self, data: Any) -> Any:
        if data is None:
            return None
        if isinstance(data, str):
            return self.redact_text(data)
        if isinstance(data, list):
            return [self.redact_data(item) for item in data]
        if isinstance(data, dict):
            out: dict[str, Any] = {}
            for k, v in data.items():
                # Empty values hold nothing to hide, and keeping them lets checks tell them from real ones.
                if str(k).lower() in SENSITIVE_FIELD_KEYS and v not in (None, ""):
                    out[k] = "[REDACTED]"
                else:
                    out[k] = self.redact_data(v)
            return out
        return copy.deepcopy(data)


class CancellationToken:
    """Thread/async-safe emergency stop flag."""

    def __init__(self) -> None:
        self._stopped = False
        self.reason: str = ""

    def stop(self, reason: str = "Emergency stop triggered by user") -> None:
        self._stopped = True
        self.reason = reason

    @property
    def is_stopped(self) -> bool:
        return self._stopped

    def check(self) -> None:
        if self._stopped:
            raise EmergencyStopError(self.reason or "Execution stopped")


@dataclass
class BudgetState:
    max_requests: int = 150
    max_time_seconds: float = 180.0
    max_cost_usd: float = 0.50
    requests_used: int = 0
    tokens_used: int = 0
    reserved_cost_usd: float = 0.0
    settled_cost_usd: float = 0.0
    started_monotonic: float = field(default_factory=time.monotonic)
    reservations: dict[str, float] = field(default_factory=dict)

    def elapsed_seconds(self) -> float:
        return round(time.monotonic() - self.started_monotonic, 3)

    def check_time(self) -> None:
        if self.elapsed_seconds() > self.max_time_seconds:
            raise BudgetExceededError(
                f"Time budget exceeded ({self.elapsed_seconds():.1f}s > {self.max_time_seconds:.1f}s)"
            )

    def consume_request(self) -> None:
        self.check_time()
        if self.requests_used >= self.max_requests:
            raise BudgetExceededError(
                f"Request budget exceeded ({self.requests_used}/{self.max_requests})"
            )
        self.requests_used += 1

    def reserve_cost(self, worst_case_usd: float) -> str:
        self.check_time()
        projected = self.settled_cost_usd + self.reserved_cost_usd + worst_case_usd
        if projected > self.max_cost_usd + 1e-9:
            raise BudgetExceededError(
                f"AI cost budget exceeded (projected ${projected:.4f} > cap ${self.max_cost_usd:.4f})"
            )
        res_id = f"res_{uuid.uuid4().hex[:10]}"
        self.reservations[res_id] = worst_case_usd
        self.reserved_cost_usd += worst_case_usd
        return res_id

    def settle_cost(self, res_id: str, actual_usd: float, tokens: int) -> None:
        reserved = self.reservations.pop(res_id, 0.0)
        self.reserved_cost_usd = max(0.0, self.reserved_cost_usd - reserved)
        self.settled_cost_usd += max(0.0, actual_usd)
        self.tokens_used += max(0, tokens)

    def release_reservation(self, res_id: str) -> None:
        reserved = self.reservations.pop(res_id, 0.0)
        self.reserved_cost_usd = max(0.0, self.reserved_cost_usd - reserved)

    def snapshot(self) -> dict[str, Any]:
        return {
            "requests_used": self.requests_used,
            "max_requests": self.max_requests,
            "elapsed_seconds": self.elapsed_seconds(),
            "max_time_seconds": self.max_time_seconds,
            "tokens_used": self.tokens_used,
            "settled_cost_usd": round(self.settled_cost_usd, 6),
            "reserved_cost_usd": round(self.reserved_cost_usd, 6),
            "max_cost_usd": self.max_cost_usd,
        }


class TokenBucketRateLimiter:
    """Async token-bucket rate limiter to prevent overwhelming authorized targets."""

    def __init__(self, rps: float = 30.0) -> None:
        self._rps = max(1.0, rps)
        self._min_interval = 1.0 / self._rps
        self._last_ts = 0.0
        self._lock = asyncio.Lock()

    async def acquire(self) -> None:
        async with self._lock:
            now = time.monotonic()
            wait = self._min_interval - (now - self._last_ts)
            if wait > 0:
                await asyncio.sleep(wait)
            self._last_ts = time.monotonic()


MUTATING_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
DESTRUCTIVE_METHODS = {"DELETE"}

_MAINTENANCE_SEGMENT = re.compile(
    r"(create|reset|re-?seed|seed|init|drop|wipe|purge|truncate|flush|destroy|clear|delete|shutdown|restart|populate)"
    r"([-_]?(db|database|data|all|cache|tables?))?",
    re.IGNORECASE,
)


def changes_state_on_get(path: str) -> bool:
    """True for routes such as `GET /createdb` that rewrite or erase the target's data."""
    segments = [s for s in path.split("/") if s and "{" not in s]
    return bool(segments) and _MAINTENANCE_SEGMENT.fullmatch(segments[-1]) is not None


class SafetyPolicy:
    """Enforces host allowlist, read-only mode, destructive-request gates, rate limits, and audit trail."""

    def __init__(
        self,
        allowed_hosts: list[str] | None = None,
        read_only: bool = False,
        allow_destructive: bool = False,
        rate_limit_rps: float = 30.0,
        max_concurrency: int = 4,
        audit_callback: Callable[[str, str, dict[str, Any]], None] | None = None,
    ) -> None:
        self.allowed_hosts = {h.strip().lower() for h in (allowed_hosts or ["localhost", "127.0.0.1"]) if h.strip()}
        self.read_only = read_only
        self.allow_destructive = allow_destructive
        self.rate_limiter = TokenBucketRateLimiter(rate_limit_rps)
        self.semaphore = asyncio.Semaphore(max(1, max_concurrency))
        self._audit = audit_callback

    def _log_audit(self, action: str, outcome: str, details: dict[str, Any]) -> None:
        if self._audit:
            self._audit(action, outcome, details)

    def check_url_allowed(self, url: str) -> None:
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https"):
            self._log_audit("policy_check", "blocked", {"url": url, "reason": "invalid_scheme"})
            raise PolicyViolationError(f"Blocked URL scheme '{parsed.scheme}': only http/https allowed")
        host = (parsed.hostname or "").lower()
        if not host or host not in self.allowed_hosts:
            self._log_audit("policy_check", "blocked", {"url": url, "host": host, "reason": "host_not_allowlisted"})
            raise PolicyViolationError(
                f"Host '{host}' is not in allowed_hosts ({sorted(self.allowed_hosts)}). "
                "Testing is restricted to explicitly authorized environments."
            )

    def check_request(
        self, method: str, url: str, destructive_hint: bool = False, is_auth_login: bool = False
    ) -> None:
        m = method.upper()
        self.check_url_allowed(url)

        if self.read_only and m in MUTATING_METHODS and not is_auth_login:
            self._log_audit("policy_check", "blocked", {"method": m, "url": url, "reason": "read_only_mode"})
            raise PolicyViolationError(f"Blocked {m} {url}: read_only mode is active")

        if (m in DESTRUCTIVE_METHODS or destructive_hint) and not self.allow_destructive:
            self._log_audit("policy_check", "blocked", {"method": m, "url": url, "reason": "destructive_gate"})
            raise PolicyViolationError(
                f"Blocked destructive request {m} {url}: requires explicit allow_destructive approval gate"
            )

        self._log_audit("policy_check", "allowed", {"method": m, "url": url})
