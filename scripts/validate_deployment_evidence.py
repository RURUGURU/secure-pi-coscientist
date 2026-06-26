from __future__ import annotations

import argparse
import sys
from pathlib import Path
from urllib.parse import urlparse

from evidence_next_steps import print_next_step, print_next_step_for_deployment_status
from evidence_common import evidence_freshness_status, is_public_session_id, is_public_worker_identity
from validate_direct_ip_evidence import _load_evidence as _load_direct_ip_evidence
from validate_direct_ip_evidence import _validate_evidence as _validate_direct_ip_evidence
from validate_pc2_readiness_evidence import _load_evidence as _load_pc2_evidence
from validate_pc2_readiness_evidence import _validate_evidence as _validate_pc2_evidence


def _map_pc2_status(message: str) -> str:
    if message == "evidence_status=not_direct_bind":
        return "deployment_evidence_status=pc2_not_direct_bind"
    if message == "evidence_status=missing_allow_clients":
        return "deployment_evidence_status=pc2_missing_allow_clients"
    if message == "evidence_status=llm_not_ready":
        return "deployment_evidence_status=pc2_llm_not_ready"
    if message == "evidence_status=source_not_traceable":
        return "deployment_evidence_status=pc2_source_not_traceable"
    return f"deployment_evidence_status=pc2_invalid:{message.removeprefix('evidence_status=')}"


def _map_direct_ip_status(message: str) -> str:
    if message == "evidence_status=not_two_machine":
        return "deployment_evidence_status=not_two_machine"
    if message == "evidence_status=llm_not_ready":
        return "deployment_evidence_status=worker_llm_not_ready"
    return f"deployment_evidence_status=direct_ip_invalid:{message.removeprefix('evidence_status=')}"


def _pc2_bind_host(payload: dict) -> str:
    worker = payload.get("worker")
    if not isinstance(worker, dict):
        return ""
    return str(worker.get("bind_host", ""))


def _pc2_worker_identity(payload: dict) -> str:
    worker = payload.get("worker")
    if not isinstance(worker, dict):
        return ""
    identity = str(worker.get("worker_identity", ""))
    return identity if is_public_worker_identity(identity) else ""


def _direct_worker_host(payload: dict) -> str:
    return urlparse(str(payload.get("worker_url", ""))).hostname or ""


def _direct_worker_identity(payload: dict) -> str:
    identity = str(payload.get("worker_identity", ""))
    return identity if is_public_worker_identity(identity) else ""


def _pc2_bind_port(payload: dict) -> int:
    worker = payload.get("worker")
    if not isinstance(worker, dict):
        return 0
    try:
        return int(worker.get("bind_port", 0))
    except (TypeError, ValueError):
        return 0


def _direct_worker_port(payload: dict) -> int:
    parsed = urlparse(str(payload.get("worker_url", "")))
    return parsed.port or 0


def _evidence_hosts_match(pc2_payload: dict, direct_ip_payload: dict) -> bool:
    pc2_identity = _pc2_worker_identity(pc2_payload)
    direct_identity = _direct_worker_identity(direct_ip_payload)
    if pc2_identity or direct_identity:
        return bool(pc2_identity and direct_identity and pc2_identity == direct_identity)
    pc2_host = _pc2_bind_host(pc2_payload)
    direct_host = _direct_worker_host(direct_ip_payload)
    return bool(pc2_host and direct_host and pc2_host == direct_host)


def _evidence_ports_match(pc2_payload: dict, direct_ip_payload: dict) -> bool:
    if _pc2_worker_identity(pc2_payload) and _direct_worker_identity(direct_ip_payload):
        return True
    pc2_port = _pc2_bind_port(pc2_payload)
    direct_port = _direct_worker_port(direct_ip_payload)
    return bool(pc2_port and direct_port and pc2_port == direct_port)


def _session_consistency_status(pc2_payload: dict, direct_ip_payload: dict) -> str:
    pc2_session = str(pc2_payload.get("session_id", ""))
    direct_session = str(direct_ip_payload.get("session_id", ""))
    if not pc2_session or not direct_session:
        return "missing_session_id"
    if not is_public_session_id(pc2_session) or not is_public_session_id(direct_session):
        return "invalid_session_id"
    if pc2_session != direct_session:
        return "session_id_mismatch"
    return "ok"


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate complete PI Agent split-PC direct-IP deployment evidence.")
    parser.add_argument("--pc2-readiness", required=True, help="PC2-local readiness evidence JSON.")
    parser.add_argument("--direct-ip", required=True, help="PC1-to-PC2 direct-IP check evidence JSON.")
    parser.add_argument("--require-source-traceable", action="store_true", help="Require PC2 readiness evidence from a clean git checkout.")
    parser.add_argument(
        "--allow-insecure-http",
        action="store_true",
        help="Deprecated diagnostic flag. Release evidence still requires SSH tunnel loopback or HTTPS/TLS.",
    )
    args = parser.parse_args()

    try:
        pc2_payload = _load_pc2_evidence(Path(args.pc2_readiness))
        direct_ip_payload = _load_direct_ip_evidence(Path(args.direct_ip))
    except Exception:
        print("deployment_evidence_status=invalid_json")
        print_next_step("run_pc2_readiness")
        print_next_step("run_direct_ip_check")
        return 2

    pc2_status, pc2_message = _validate_pc2_evidence(
        pc2_payload,
        require_direct_bind=True,
        require_llm_ready=True,
        require_source_traceable=args.require_source_traceable,
    )
    if pc2_status != 0:
        mapped = _map_pc2_status(pc2_message)
        print(mapped)
        print_next_step_for_deployment_status(mapped)
        return pc2_status

    direct_status, direct_message = _validate_direct_ip_evidence(
        direct_ip_payload,
        require_non_loopback=True,
        require_llm_ready=True,
        allow_insecure_http=False,
        require_secure_transport=True,
    )
    if direct_status != 0:
        mapped = _map_direct_ip_status(direct_message)
        print(mapped)
        print_next_step_for_deployment_status(mapped)
        return direct_status

    if not _evidence_hosts_match(pc2_payload, direct_ip_payload):
        message = "deployment_evidence_status=evidence_mismatch"
        print(message)
        print_next_step_for_deployment_status(message)
        return 6

    if not _evidence_ports_match(pc2_payload, direct_ip_payload):
        message = "deployment_evidence_status=evidence_mismatch"
        print(message)
        print_next_step_for_deployment_status(message)
        return 6

    if _session_consistency_status(pc2_payload, direct_ip_payload) != "ok":
        message = "deployment_evidence_status=evidence_mismatch"
        print(message)
        print_next_step_for_deployment_status(message)
        return 6

    if evidence_freshness_status(pc2_payload, direct_ip_payload) != "ok":
        message = "deployment_evidence_status=evidence_stale"
        print(message)
        print_next_step_for_deployment_status(message)
        return 6

    print("deployment_evidence_status=ok")
    return 0


if __name__ == "__main__":
    sys.exit(main())
