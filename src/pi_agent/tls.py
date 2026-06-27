"""Optional TLS / mTLS for the PC1 web and PC2 worker HTTP servers.

Transport security is opt-in via environment variables so the loopback demo and
tests run as plain HTTP unchanged, while a production deployment can require
HTTPS (and optionally mutual TLS) without an external reverse proxy:

  <PREFIX>_TLS_CERT       server certificate chain (PEM)   -> enables HTTPS
  <PREFIX>_TLS_KEY        server private key (PEM)         -> enables HTTPS
  <PREFIX>_TLS_CLIENT_CA  CA to verify client certs (PEM)  -> enables mTLS

PREFIX is ``PI_AGENT_WEB`` for the PC1 web server and ``PI_AGENT_WORKER`` for the
PC2 worker. Both cert and key must be set together to enable TLS.
"""

from __future__ import annotations

import os
import ssl


class TLSConfigError(ValueError):
    """Raised when TLS env vars are partially or invalidly configured."""


def server_ssl_context(prefix: str) -> ssl.SSLContext | None:
    cert = os.environ.get(f"{prefix}_TLS_CERT", "").strip()
    key = os.environ.get(f"{prefix}_TLS_KEY", "").strip()
    client_ca = os.environ.get(f"{prefix}_TLS_CLIENT_CA", "").strip()

    if not cert and not key:
        if client_ca:
            raise TLSConfigError(f"{prefix}_TLS_CLIENT_CA set without {prefix}_TLS_CERT/{prefix}_TLS_KEY")
        return None
    if not cert or not key:
        raise TLSConfigError(f"{prefix}_TLS_CERT and {prefix}_TLS_KEY must be set together")

    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    # Floor at TLS 1.2; modern Python negotiates 1.3 when available.
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(certfile=cert, keyfile=key)
    if client_ca:
        # Mutual TLS: require and verify a client certificate.
        context.verify_mode = ssl.CERT_REQUIRED
        context.load_verify_locations(cafile=client_ca)
    return context


def maybe_wrap_server_socket(server: "object", prefix: str) -> bool:
    """Wrap ``server.socket`` in TLS if configured. Returns True if HTTPS is on."""

    context = server_ssl_context(prefix)
    if context is None:
        return False
    server.socket = context.wrap_socket(server.socket, server_side=True)  # type: ignore[attr-defined]
    return True
