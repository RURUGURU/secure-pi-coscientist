from __future__ import annotations

from http.client import HTTPMessage


def parse_allowed_clients(value: str | None) -> set[str]:
    if not value:
        return {"127.0.0.1", "::1"}
    return {item.strip() for item in value.split(",") if item.strip()}


def is_client_allowed(client_ip: str, allowed_clients: set[str]) -> bool:
    return client_ip in allowed_clients


def is_authorized(headers: HTTPMessage, token: str | None) -> bool:
    if not token:
        return False
    auth = headers.get("Authorization", "")
    explicit = headers.get("X-PI-Agent-Token", "")
    return auth == f"Bearer {token}" or explicit == token
