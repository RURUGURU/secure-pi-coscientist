from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from urllib.parse import urlparse

import check_plan_consistency
from evidence_next_steps import NEXT_STEP_BY_DEPLOYMENT_STATUS
from evidence_next_steps import print_next_step as _print_next_step
from evidence_next_steps import print_next_step_for_deployment_status as _print_next_step_for_deployment_status
from evidence_common import evidence_freshness_status, is_public_session_id, is_public_worker_identity
from validate_deployment_evidence import _map_direct_ip_status, _map_pc2_status
from validate_direct_ip_evidence import _load_evidence as _load_direct_ip_evidence
from validate_direct_ip_evidence import _validate_evidence as _validate_direct_ip_evidence
from validate_pc2_readiness_evidence import _load_evidence as _load_pc2_evidence
from validate_pc2_readiness_evidence import _validate_evidence as _validate_pc2_evidence


def _status_value(message: str) -> str:
    return message.removeprefix("evidence_status=")


def _display_status_value(message: str) -> str:
    if message.startswith("evidence_status="):
        return _status_value(message)
    return message


def _load_or_invalid(path_text: str, *, kind: str) -> tuple[dict, int, str]:
    try:
        if kind == "pc2":
            return _load_pc2_evidence(Path(path_text)), 0, "ok"
        if kind == "json":
            return json.loads(Path(path_text).read_text(encoding="utf-8")), 0, "ok"
        return _load_direct_ip_evidence(Path(path_text)), 0, "ok"
    except (OSError, json.JSONDecodeError, ValueError):
        return {}, 2, "invalid_json"


def _worker_host_from_direct_evidence(payload: dict) -> str:
    worker_url = str(payload.get("worker_url", ""))
    return urlparse(worker_url).hostname or ""


def _worker_identity_from_direct_evidence(payload: dict) -> str:
    identity = str(payload.get("worker_identity", ""))
    return identity if is_public_worker_identity(identity) else ""


def _worker_port_from_direct_evidence(payload: dict) -> int:
    worker_url = str(payload.get("worker_url", ""))
    return urlparse(worker_url).port or 0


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


def _pc2_bind_port(payload: dict) -> int:
    worker = payload.get("worker")
    if not isinstance(worker, dict):
        return 0
    try:
        return int(worker.get("bind_port", 0))
    except (TypeError, ValueError):
        return 0


def _evidence_hosts_match(pc2_payload: dict, direct_payload: dict) -> bool:
    pc2_identity = _pc2_worker_identity(pc2_payload)
    direct_identity = _worker_identity_from_direct_evidence(direct_payload)
    if pc2_identity or direct_identity:
        return bool(pc2_identity and direct_identity and pc2_identity == direct_identity)
    pc2_host = _pc2_bind_host(pc2_payload)
    direct_host = _worker_host_from_direct_evidence(direct_payload)
    return bool(pc2_host and direct_host and pc2_host == direct_host)


def _evidence_ports_match(pc2_payload: dict, direct_payload: dict) -> bool:
    if _pc2_worker_identity(pc2_payload) and _worker_identity_from_direct_evidence(direct_payload):
        return True
    pc2_port = _pc2_bind_port(pc2_payload)
    direct_port = _worker_port_from_direct_evidence(direct_payload)
    return bool(pc2_port and direct_port and pc2_port == direct_port)


def _session_consistency_status(pc2_payload: dict, direct_payload: dict) -> str:
    pc2_session = str(pc2_payload.get("session_id", ""))
    direct_session = str(direct_payload.get("session_id", ""))
    if not pc2_session or not direct_session:
        return "missing_session_id"
    if not is_public_session_id(pc2_session) or not is_public_session_id(direct_session):
        return "invalid_session_id"
    if pc2_session != direct_session:
        return "session_id_mismatch"
    return "ok"


def _session_group_consistency_status(*payloads: dict) -> str:
    session_ids = [str(payload.get("session_id", "")) for payload in payloads]
    if any(not session_id for session_id in session_ids):
        return "missing_session_id"
    if any(not is_public_session_id(session_id) for session_id in session_ids):
        return "invalid_session_id"
    if len(set(session_ids)) != 1:
        return "session_id_mismatch"
    return "ok"


def _validate_reboot_recovery_evidence(payload: dict) -> tuple[int, str]:
    if payload.get("schema_version") != 1:
        return 2, "invalid_schema"
    session_id = str(payload.get("session_id", ""))
    if not session_id or not is_public_session_id(session_id):
        return 6, "invalid_session_id"
    if payload.get("public_payload_safe") is not True:
        return 6, "public_payload_not_safe"
    if payload.get("overall_status") != "ok":
        return 6, "not_ready"
    checks = payload.get("checks", {})
    if not isinstance(checks, dict) or not checks or any(value is not True for value in checks.values()):
        return 6, "not_ready"
    operator_safety = payload.get("operator_safety", {})
    if not isinstance(operator_safety, dict) or operator_safety.get("reboot_safety_status") != "ready":
        return 6, "reboot_safety_not_ready"
    return 0, "ok"


def _print_next_step_for_loaded_evidence_failure(kind: str, message: str) -> None:
    if message in {"ok", "evidence_status=ok"}:
        return
    if kind == "pc2":
        mapped = _map_pc2_status(message) if message.startswith("evidence_status=") else "deployment_evidence_status=pc2_invalid:invalid_json"
    else:
        mapped = (
            _map_direct_ip_status(message)
            if message.startswith("evidence_status=")
            else "deployment_evidence_status=direct_ip_invalid:invalid_json"
        )
    _print_next_step_for_deployment_status(mapped)


def main() -> int:
    parser = argparse.ArgumentParser(description="Run PI Agent direct-IP demo go/no-go checks.")
    parser.add_argument("--pc2-readiness", help="PC2-local readiness evidence JSON from check_pc2_readiness.py.")
    parser.add_argument("--direct-ip", help="PC1-to-PC2 direct-IP evidence JSON from check_direct_ip.py.")
    parser.add_argument("--reboot-recovery", help="PC2 reboot recovery evidence JSON from check_pc2_reboot_recovery.py.")
    parser.add_argument("--post-reboot-direct-ip", help="PC1-to-PC2 direct-IP evidence JSON from the post-reboot target-network check.")
    parser.add_argument(
        "--allow-insecure-http",
        action="store_true",
        help="Deprecated diagnostic flag. Final go/no-go still requires SSH tunnel loopback or HTTPS/TLS evidence.",
    )
    parser.add_argument("--require-source-traceable", action="store_true", help="Require PC2 readiness evidence from a clean git checkout.")
    parser.add_argument(
        "--require-reboot-recovery",
        action="store_true",
        help="Require reboot recovery and post-reboot direct-IP evidence as part of release go/no-go.",
    )
    args = parser.parse_args()

    plan_status = check_plan_consistency.main()
    if plan_status != 0:
        print("go_no_go_status=plan_inconsistent")
        return plan_status

    if not args.pc2_readiness or not args.direct_ip:
        print(f"pc2_readiness={'provided' if args.pc2_readiness else 'missing'}")
        print(f"direct_ip={'provided' if args.direct_ip else 'missing'}")
        if args.require_reboot_recovery:
            print(f"reboot_recovery={'provided' if args.reboot_recovery else 'missing'}")
            print(f"post_reboot_direct_ip={'provided' if args.post_reboot_direct_ip else 'missing'}")
        if not args.pc2_readiness:
            _print_next_step("run_pc2_readiness")
        if not args.direct_ip:
            _print_next_step("run_direct_ip_check")
        if args.require_reboot_recovery and (not args.reboot_recovery or not args.post_reboot_direct_ip):
            _print_next_step(NEXT_STEP_BY_DEPLOYMENT_STATUS["reboot_recovery_missing"])
        print("go_no_go_status=missing_evidence")
        return 4

    if args.require_reboot_recovery and (not args.reboot_recovery or not args.post_reboot_direct_ip):
        print("reboot_recovery=missing" if not args.reboot_recovery else "reboot_recovery=provided")
        print("post_reboot_direct_ip=missing" if not args.post_reboot_direct_ip else "post_reboot_direct_ip=provided")
        _print_next_step(NEXT_STEP_BY_DEPLOYMENT_STATUS["reboot_recovery_missing"])
        print("go_no_go_status=missing_evidence")
        return 4
    if bool(args.reboot_recovery) != bool(args.post_reboot_direct_ip):
        print("reboot_recovery=provided" if args.reboot_recovery else "reboot_recovery=missing")
        print("post_reboot_direct_ip=provided" if args.post_reboot_direct_ip else "post_reboot_direct_ip=missing")
        _print_next_step(NEXT_STEP_BY_DEPLOYMENT_STATUS["reboot_recovery_missing"])
        print("go_no_go_status=missing_evidence")
        return 4

    pc2_payload, pc2_load_status, pc2_load_message = _load_or_invalid(args.pc2_readiness, kind="pc2")
    direct_payload, direct_load_status, direct_load_message = _load_or_invalid(args.direct_ip, kind="direct_ip")
    reboot_payload: dict = {}
    post_reboot_payload: dict = {}
    reboot_load_status = 0
    reboot_load_message = "ok"
    post_reboot_load_status = 0
    post_reboot_load_message = "ok"
    should_validate_reboot = bool(args.require_reboot_recovery or (args.reboot_recovery and args.post_reboot_direct_ip))
    if should_validate_reboot:
        reboot_payload, reboot_load_status, reboot_load_message = _load_or_invalid(args.reboot_recovery or "", kind="json")
        post_reboot_payload, post_reboot_load_status, post_reboot_load_message = _load_or_invalid(
            args.post_reboot_direct_ip or "", kind="direct_ip"
        )
    if pc2_load_status != 0 or direct_load_status != 0 or reboot_load_status != 0 or post_reboot_load_status != 0:
        if pc2_load_status == 0:
            _, pc2_load_message = _validate_pc2_evidence(
                pc2_payload,
                require_direct_bind=True,
                require_llm_ready=True,
                require_source_traceable=args.require_source_traceable,
            )
        if direct_load_status == 0:
            _, direct_load_message = _validate_direct_ip_evidence(
                direct_payload,
                require_non_loopback=True,
                require_llm_ready=True,
                allow_insecure_http=False,
                require_secure_transport=True,
            )
        if should_validate_reboot and reboot_load_status == 0:
            _, reboot_load_message = _validate_reboot_recovery_evidence(reboot_payload)
        if should_validate_reboot and post_reboot_load_status == 0:
            _, post_reboot_load_message = _validate_direct_ip_evidence(
                post_reboot_payload,
                require_non_loopback=True,
                require_llm_ready=True,
                allow_insecure_http=False,
                require_secure_transport=True,
            )
        print(f"pc2_readiness={_display_status_value(pc2_load_message)}")
        print(f"direct_ip={_display_status_value(direct_load_message)}")
        if should_validate_reboot:
            print(f"reboot_recovery={_display_status_value(reboot_load_message)}")
            print(f"post_reboot_direct_ip={_display_status_value(post_reboot_load_message)}")
        if pc2_load_status != 0:
            _print_next_step("run_pc2_readiness")
        else:
            _print_next_step_for_loaded_evidence_failure("pc2", pc2_load_message)
        if direct_load_status != 0:
            _print_next_step("run_direct_ip_check")
        else:
            _print_next_step_for_loaded_evidence_failure("direct_ip", direct_load_message)
        if should_validate_reboot:
            if reboot_load_status != 0:
                _print_next_step(NEXT_STEP_BY_DEPLOYMENT_STATUS["reboot_recovery_not_ready"])
            elif reboot_load_message != "ok":
                _print_next_step_for_deployment_status(
                    f"deployment_evidence_status=reboot_recovery_invalid:{reboot_load_message}"
                )
            if post_reboot_load_status != 0:
                _print_next_step(NEXT_STEP_BY_DEPLOYMENT_STATUS["post_reboot_not_ready"])
            elif post_reboot_load_message != "ok":
                _print_next_step_for_deployment_status(_map_direct_ip_status(post_reboot_load_message))
        print("go_no_go_status=invalid_evidence")
        return pc2_load_status or direct_load_status or reboot_load_status or post_reboot_load_status

    pc2_status, pc2_message = _validate_pc2_evidence(
        pc2_payload,
        require_direct_bind=True,
        require_llm_ready=True,
        require_source_traceable=args.require_source_traceable,
    )
    direct_status, direct_message = _validate_direct_ip_evidence(
        direct_payload,
        require_non_loopback=True,
        require_llm_ready=True,
        allow_insecure_http=False,
        require_secure_transport=True,
    )
    reboot_status = 0
    reboot_message = "ok"
    post_reboot_status = 0
    post_reboot_message = "ok"
    if should_validate_reboot:
        reboot_status, reboot_message = _validate_reboot_recovery_evidence(reboot_payload)
        post_reboot_status, post_reboot_message = _validate_direct_ip_evidence(
            post_reboot_payload,
            require_non_loopback=True,
            require_llm_ready=True,
            allow_insecure_http=False,
            require_secure_transport=True,
        )

    print(f"pc2_readiness={_status_value(pc2_message)}")
    print(f"direct_ip={_status_value(direct_message)}")
    if should_validate_reboot:
        print(f"reboot_recovery={_display_status_value(reboot_message)}")
        print(f"post_reboot_direct_ip={_status_value(post_reboot_message)}")

    if pc2_status != 0 or direct_status != 0 or reboot_status != 0 or post_reboot_status != 0:
        primary_mapped = ""
        if pc2_status != 0:
            primary_mapped = _map_pc2_status(pc2_message)
            print(primary_mapped)
            _print_next_step_for_deployment_status(primary_mapped)
        if direct_status != 0:
            direct_mapped = _map_direct_ip_status(direct_message)
            if not primary_mapped:
                primary_mapped = direct_mapped
            print(direct_mapped)
            _print_next_step_for_deployment_status(direct_mapped)
        if reboot_status != 0:
            reboot_mapped = f"deployment_evidence_status=reboot_recovery_invalid:{reboot_message}"
            if reboot_message in {"not_ready", "reboot_safety_not_ready"}:
                reboot_mapped = "deployment_evidence_status=reboot_recovery_not_ready"
            if not primary_mapped:
                primary_mapped = reboot_mapped
            print(reboot_mapped)
            _print_next_step_for_deployment_status(reboot_mapped)
        if post_reboot_status != 0:
            post_reboot_mapped = _map_direct_ip_status(post_reboot_message).replace(
                "deployment_evidence_status=direct_ip_invalid:",
                "deployment_evidence_status=post_reboot_invalid:",
            )
            if post_reboot_message == "evidence_status=llm_not_ready":
                post_reboot_mapped = "deployment_evidence_status=post_reboot_not_ready"
            if not primary_mapped:
                primary_mapped = post_reboot_mapped
            print(post_reboot_mapped)
            _print_next_step_for_deployment_status(post_reboot_mapped)
        print(f"go_no_go_status=not_ready:{primary_mapped.removeprefix('deployment_evidence_status=')}")
        return pc2_status or direct_status or reboot_status or post_reboot_status

    if not _evidence_hosts_match(pc2_payload, direct_payload):
        print("evidence_consistency=worker_host_mismatch")
        _print_next_step(NEXT_STEP_BY_DEPLOYMENT_STATUS["evidence_mismatch"])
        print("go_no_go_status=not_ready:evidence_mismatch")
        return 6

    if not _evidence_ports_match(pc2_payload, direct_payload):
        print("evidence_consistency=worker_port_mismatch")
        _print_next_step(NEXT_STEP_BY_DEPLOYMENT_STATUS["evidence_mismatch"])
        print("go_no_go_status=not_ready:evidence_mismatch")
        return 6

    session_status = _session_consistency_status(pc2_payload, direct_payload)
    if session_status != "ok":
        print(f"evidence_consistency={session_status}")
        _print_next_step(NEXT_STEP_BY_DEPLOYMENT_STATUS["evidence_mismatch"])
        print("go_no_go_status=not_ready:evidence_mismatch")
        return 6

    if should_validate_reboot:
        reboot_session_status = _session_group_consistency_status(
            pc2_payload,
            direct_payload,
            reboot_payload,
            post_reboot_payload,
        )
        if reboot_session_status != "ok":
            print(f"evidence_consistency={reboot_session_status}")
            _print_next_step(NEXT_STEP_BY_DEPLOYMENT_STATUS["evidence_mismatch"])
            print("go_no_go_status=not_ready:evidence_mismatch")
            return 6
        if not _evidence_hosts_match(pc2_payload, post_reboot_payload):
            print("evidence_consistency=post_reboot_worker_host_mismatch")
            _print_next_step(NEXT_STEP_BY_DEPLOYMENT_STATUS["evidence_mismatch"])
            print("go_no_go_status=not_ready:evidence_mismatch")
            return 6
        if not _evidence_ports_match(pc2_payload, post_reboot_payload):
            print("evidence_consistency=post_reboot_worker_port_mismatch")
            _print_next_step(NEXT_STEP_BY_DEPLOYMENT_STATUS["evidence_mismatch"])
            print("go_no_go_status=not_ready:evidence_mismatch")
            return 6

    freshness_payloads = [pc2_payload, direct_payload]
    if should_validate_reboot:
        freshness_payloads.extend([reboot_payload, post_reboot_payload])
    freshness_status = evidence_freshness_status(*freshness_payloads)
    if freshness_status != "ok":
        print(f"evidence_consistency={freshness_status}")
        _print_next_step(NEXT_STEP_BY_DEPLOYMENT_STATUS["evidence_stale"])
        print("go_no_go_status=not_ready:evidence_stale")
        return 6

    print("deployment_evidence_status=ok")
    print("go_no_go_status=ready")
    return 0


if __name__ == "__main__":
    sys.exit(main())
