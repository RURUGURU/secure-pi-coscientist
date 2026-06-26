from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from evidence_common import is_public_worker_identity
from validate_direct_ip_evidence import _payload_is_public_safe


ALLOWED_REGISTRY_STATUSES = {"ok", "not_configured"}
ALLOWED_LLM_STATUSES = {"ok", "waiting_for_llm", "skipped", "not_run"}


def _load_evidence(path: Path) -> dict[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("evidence must be a JSON object")
    return payload


def _validate_evidence(
    payload: dict[str, Any],
    *,
    require_direct_bind: bool,
    require_llm_ready: bool,
    require_source_traceable: bool = False,
) -> tuple[int, str]:
    if payload.get("schema_version") != 1:
        return 2, "evidence_status=invalid_schema"
    if payload.get("public_payload_safe") is not True:
        return 3, "evidence_status=unsafe_public_payload"
    if not _payload_is_public_safe(payload):
        return 3, "evidence_status=unsafe_evidence_payload"
    if payload.get("overall_status") != "ok":
        return 3, "evidence_status=failed_readiness"

    worker = payload.get("worker")
    if not isinstance(worker, dict):
        return 2, "evidence_status=invalid_worker"
    if worker.get("auth") != "present":
        return 3, "evidence_status=missing_auth"
    bind = worker.get("bind")
    if bind not in {"loopback", "direct_ip", "broad"}:
        return 2, "evidence_status=invalid_bind"
    if require_direct_bind and bind != "direct_ip":
        return 4, "evidence_status=not_direct_bind"
    worker_identity = str(worker.get("worker_identity", ""))
    if worker_identity and not is_public_worker_identity(worker_identity):
        return 2, "evidence_status=invalid_worker_identity"
    if require_direct_bind and not worker_identity:
        if not str(worker.get("bind_host", "")).strip():
            return 4, "evidence_status=missing_bind_host"
        try:
            bind_port = int(worker.get("bind_port", 0))
        except (TypeError, ValueError):
            bind_port = 0
        if not (1 <= bind_port <= 65535):
            return 4, "evidence_status=missing_bind_port"
    if bind == "direct_ip" and worker.get("allow_clients") != "present":
        return 4, "evidence_status=missing_allow_clients"

    checks = payload.get("checks")
    if not isinstance(checks, dict):
        return 2, "evidence_status=invalid_checks"
    source = payload.get("source") if isinstance(payload.get("source"), dict) else {}
    if require_source_traceable:
        if checks.get("source") != "ok" or source.get("traceable") is not True:
            return 6, "evidence_status=source_not_traceable"
    for check_name in ("dataset_manifests", "metrics_files", "public_artifacts"):
        if checks.get(check_name) not in ALLOWED_REGISTRY_STATUSES:
            return 3, f"evidence_status=missing_ok_check:{check_name}"

    llama_status = checks.get("llama_cpp")
    if llama_status not in ALLOWED_LLM_STATUSES:
        return 3, "evidence_status=missing_ok_check:llama_cpp"
    if require_llm_ready and llama_status != "ok":
        return 5, "evidence_status=llm_not_ready"

    return 0, "evidence_status=ok"


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate PC2 local readiness evidence JSON.")
    parser.add_argument("evidence_json")
    parser.add_argument("--require-direct-bind", action="store_true")
    parser.add_argument("--require-llm-ready", action="store_true")
    parser.add_argument("--require-source-traceable", action="store_true")
    args = parser.parse_args()

    try:
        payload = _load_evidence(Path(args.evidence_json))
    except (OSError, json.JSONDecodeError, ValueError):
        print("evidence_status=invalid_json")
        return 2

    status, message = _validate_evidence(
        payload,
        require_direct_bind=args.require_direct_bind,
        require_llm_ready=args.require_llm_ready,
        require_source_traceable=args.require_source_traceable,
    )
    print(message)
    return status


if __name__ == "__main__":
    sys.exit(main())
