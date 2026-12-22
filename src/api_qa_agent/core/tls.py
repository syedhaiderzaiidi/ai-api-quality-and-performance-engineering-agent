"""TLS helpers shared by the agent's HTTP clients."""

from __future__ import annotations

import ssl


def build_ssl_context() -> ssl.SSLContext | bool:
    """Verify against the OS certificate store when truststore is available, else httpx defaults."""
    try:
        import truststore

        return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    except Exception:
        return True
