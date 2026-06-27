from __future__ import annotations

from http.client import HTTPMessage
import hmac
import ipaddress


def _normalize_ip(value: str) -> str:
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        return value.strip()
    if getattr(address, "ipv4_mapped", None) is not None:
        return str(address.ipv4_mapped)
    return str(address)


def parse_allowed_clients(value: str | None) -> set[str]:
    if not value:
        return {"127.0.0.1", "::1"}
    return {_normalize_ip(item) for item in value.split(",") if item.strip()}


def is_client_allowed(client_ip: str, allowed_clients: set[str]) -> bool:
    return _normalize_ip(client_ip) in {_normalize_ip(item) for item in allowed_clients}


def is_authorized(headers: HTTPMessage, token: str | None) -> bool:
    if not token:
        return False
    auth = headers.get("Authorization", "")
    explicit = headers.get("X-PI-Agent-Token", "")
    # Constant-time comparison: a plain `==` leaks token bytes via response timing.
    return hmac.compare_digest(auth, f"Bearer {token}") or hmac.compare_digest(explicit, token)
