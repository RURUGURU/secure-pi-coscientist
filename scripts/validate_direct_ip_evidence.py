from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

from evidence_common import is_public_worker_identity
from pi_agent.network import allow_insecure_worker_http_from_env
from pi_agent.network import worker_url_policy_error


REQUIRED_OK_CHECKS = ("health", "analyze_data", "finalize_report")
SECURE_TRANSPORTS = {"https_private", "https_loopback", "ssh_tunnel_loopback", "loopback_http"}
FORBIDDEN_PUBLIC_TERMS = (
    "patient_id",
    "/data/",
    "\\data\\",
    "p12345",
    "manifest_path",
    "metrics_path",
    "authorization",
    "bearer",
    "x-api-key",
    "api_key",
    "apikey",
    "secret_key",
    "/users/",
    "/home/",
    "/mnt/",
)
FORBIDDEN_KEY_PATTERNS = (
    re.compile(r"(^|[_-])(authorization|headers?|token|secret|api[_-]?key|apikey)([_-]|$)", re.IGNORECASE),
    re.compile(r"(^|[_-])(base[_-]?url|endpoint|model[_-]?(path|file))$", re.IGNORECASE),
)
FORBIDDEN_TEXT_PATTERNS = (
    re.compile(r"[A-Za-z]:\\"),
    re.compile(r"https?://", re.IGNORECASE),
)


def _load_evidence(path: Path) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("evidence must be a JSON object")
    return payload


def _payload_is_public_safe(payload: dict[str, Any]) -> bool:
    return _node_is_public_safe(payload, path="$")


def _node_is_public_safe(value: Any, *, path: str) -> bool:
    if isinstance(value, dict):
        for key, child in value.items():
            key_text = str(key)
            if any(pattern.search(key_text) for pattern in FORBIDDEN_KEY_PATTERNS):
                return False
            if not _node_is_public_safe(child, path=f"{path}.{key_text}"):
                return False
        return True

    if isinstance(value, list):
        for index, child in enumerate(value):
            if not _node_is_public_safe(child, path=f"{path}[{index}]"):
                return False
        return True

    if not isinstance(value, str):
        return True

    lowered = value.lower()
    if any(term in lowered for term in FORBIDDEN_PUBLIC_TERMS):
        return False
    if path != "$.worker_url" and any(pattern.search(value) for pattern in FORBIDDEN_TEXT_PATTERNS):
        return False
    if path == "$.worker_url" and "@" in value:
        return False
    return True


def _validate_evidence(
    payload: dict[str, Any],
    *,
    require_non_loopback: bool,
    require_llm_ready: bool,
    allow_insecure_http: bool = False,
    require_secure_transport: bool = False,
) -> tuple[int, str]:
    if payload.get("schema_version") != 1:
        return 2, "evidence_status=invalid_schema"
    if payload.get("overall_status") != "ok":
        return 3, "evidence_status=failed_smoke"
    if payload.get("public_payload_safe") is not True:
        return 3, "evidence_status=unsafe_public_payload"
    if not _payload_is_public_safe(payload):
        return 3, "evidence_status=unsafe_evidence_payload"

    network = payload.get("network")
    if not isinstance(network, dict):
        return 2, "evidence_status=invalid_network"
    if require_secure_transport and network.get("transport") not in SECURE_TRANSPORTS:
        return 4, "evidence_status=insecure_transport"
    if require_non_loopback and network.get("is_loopback") is not False:
        return 4, "evidence_status=not_two_machine"
    worker_identity = str(payload.get("worker_identity", ""))
    if worker_identity and not is_public_worker_identity(worker_identity):
        return 2, "evidence_status=invalid_worker_identity"
    worker_url = str(payload.get("worker_url", ""))
    if worker_url:
        worker_url_error = worker_url_policy_error(worker_url, allow_insecure_http=allow_insecure_http)
        if worker_url_error is not None:
            return 4, f"evidence_status={worker_url_error}"
    if require_non_loopback and not worker_identity and not worker_url:
        return 4, "evidence_status=missing_worker_identity"

    checks = payload.get("checks")
    if not isinstance(checks, dict):
        return 2, "evidence_status=invalid_checks"
    for check in REQUIRED_OK_CHECKS:
        if checks.get(check) != "ok":
            return 3, f"evidence_status=missing_ok_check:{check}"
    if checks.get("artifact") not in {"ok", "skipped"}:
        return 3, "evidence_status=missing_ok_check:artifact"
    if require_llm_ready and checks.get("llm_propose") != "ok":
        return 5, "evidence_status=llm_not_ready"
    if checks.get("llm_propose", "skipped") not in {"ok", "waiting_for_llm", "skipped", "not_run"}:
        return 3, "evidence_status=missing_ok_check:llm_propose"

    return 0, "evidence_status=ok"


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate PI Agent direct-IP check evidence JSON.")
    parser.add_argument("evidence_json")
    parser.add_argument("--require-non-loopback", action="store_true")
    parser.add_argument("--require-llm-ready", action="store_true")
    parser.add_argument(
        "--allow-insecure-http",
        action="store_true",
        help="Permit non-loopback plain HTTP worker URLs in evidence. Prefer SSH tunnel loopback or HTTPS/TLS.",
    )
    parser.add_argument(
        "--require-secure-transport",
        action="store_true",
        help="Require evidence generated through SSH tunnel loopback or HTTPS/TLS, not raw HTTP direct-IP.",
    )
    args = parser.parse_args()

    try:
        payload = _load_evidence(Path(args.evidence_json))
    except (OSError, json.JSONDecodeError, ValueError):
        print("evidence_status=invalid_json")
        return 2

    status, message = _validate_evidence(
        payload,
        require_non_loopback=args.require_non_loopback,
        require_llm_ready=args.require_llm_ready,
        allow_insecure_http=args.allow_insecure_http or allow_insecure_worker_http_from_env(),
        require_secure_transport=args.require_secure_transport,
    )
    print(message)
    return status


if __name__ == "__main__":
    sys.exit(main())
