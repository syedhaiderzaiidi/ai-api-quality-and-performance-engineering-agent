"""The Python performance fallback must verify TLS against the OS certificate store."""

import ssl

import httpx
import truststore

from api_qa_agent.core.policy import SafetyPolicy
from api_qa_agent.performance.k6_runner import PerformanceEngine


async def test_python_fallback_uses_system_trust_store(monkeypatch, tmp_path):
    seen: list[object] = []
    real_client = httpx.AsyncClient

    def fake_client(*args, **kwargs):
        seen.append(kwargs.get("verify"))
        transport = httpx.MockTransport(lambda request: httpx.Response(200))
        return real_client(transport=transport)

    monkeypatch.setattr(httpx, "AsyncClient", fake_client)
    engine = PerformanceEngine(
        policy=SafetyPolicy(allowed_hosts=["example.test"]), scripts_dir=str(tmp_path)
    )
    result = await engine.run_profile(
        run_id="tls",
        target_base_url="https://example.test",
        endpoint="/ok",
        profile="baseline",
        vus=1,
        duration_seconds=1,
        prefer_k6=False,
    )

    assert result.failed_requests == 0
    assert len(seen) == 1
    assert isinstance(seen[0], (truststore.SSLContext, ssl.SSLContext))
