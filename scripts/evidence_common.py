from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import re
from typing import Any


SESSION_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{2,63}$")
MAX_EVIDENCE_AGE = timedelta(hours=24)
WORKER_IDENTITY_RE = re.compile(r"^worker-[a-f0-9]{64}$")


def is_public_session_id(value: str) -> bool:
    return bool(SESSION_ID_RE.fullmatch(value))


def is_optional_public_session_id(value: str) -> bool:
    return value == "" or is_public_session_id(value)


def worker_identity_for_endpoint(host: str, port: int, token: str | None) -> str:
    """Return a non-reversible worker endpoint identity for public evidence.

    # [SECURITY][Risk:High][Scope:deployment_evidence]
    # Raw PC2 private IPs and ports are useful for final consistency checks but
    # should not be copied into shareable evidence. The worker token is already
    # present on both PC1 and PC2 during evidence collection, so an HMAC lets
    # validators compare endpoint identity without storing the endpoint itself.
    """

    if not token:
        return ""
    try:
        normalized_port = int(port)
    except (TypeError, ValueError):
        return ""
    if not host or not (1 <= normalized_port <= 65535):
        return ""
    message = f"{host.lower()}:{normalized_port}".encode("utf-8")
    digest = hmac.new(token.encode("utf-8"), message, hashlib.sha256).hexdigest()
    return f"worker-{digest}"


def is_public_worker_identity(value: str) -> bool:
    return bool(WORKER_IDENTITY_RE.fullmatch(value))


def evidence_freshness_status(*payloads: dict[str, Any], now: datetime | None = None) -> str:
    """Return a public-safe freshness status for deployment evidence.

    The exact timestamp is intentionally not returned because evidence files
    can be copied between machines and may reveal operator workflow details.
    """

    current = now or datetime.now(timezone.utc)
    for payload in payloads:
        generated_at = str(payload.get("generated_at_utc", "")).strip()
        if not generated_at:
            return "missing_generated_at"
        try:
            generated_time = datetime.fromisoformat(generated_at.replace("Z", "+00:00"))
        except ValueError:
            return "invalid_generated_at"
        if generated_time.tzinfo is None:
            return "invalid_generated_at"
        generated_time = generated_time.astimezone(timezone.utc)
        if generated_time > current + timedelta(minutes=5):
            return "future_generated_at"
        if current - generated_time > MAX_EVIDENCE_AGE:
            return "evidence_stale"
    return "ok"
