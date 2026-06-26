from __future__ import annotations


NEXT_STEP_BY_DEPLOYMENT_STATUS = {
    "pc2_not_direct_bind": "rerun_pc2_readiness_with_direct_host",
    "pc2_missing_allow_clients": "set_pc2_allow_client_and_rerun_readiness",
    "pc2_llm_not_ready": "start_pc2_llama_cpp_and_rerun_readiness",
    "pc2_source_not_traceable": "use_clean_git_checkout_and_rerun_pc2_readiness",
    "not_two_machine": "rerun_direct_ip_check_against_pc2_private_ip",
    "worker_llm_not_ready": "start_pc2_llama_cpp_and_rerun_direct_ip_llm_check",
    "evidence_mismatch": "rerun_both_evidence_with_same_session_host_port",
    "evidence_stale": "rerun_both_evidence_with_fresh_session",
    "reboot_recovery_missing": "run_pc2_reboot_recovery_and_post_reboot_direct_check",
    "reboot_recovery_not_ready": "fix_pc2_reboot_recovery_and_rerun",
    "post_reboot_not_ready": "rerun_post_reboot_worker_smoke",
}


def next_step_for_deployment_status(message: str) -> str | None:
    """Return the public-safe operator action for a deployment status line."""
    status = message.removeprefix("deployment_evidence_status=")
    next_step = NEXT_STEP_BY_DEPLOYMENT_STATUS.get(status)
    if not next_step and status.startswith("pc2_invalid:"):
        next_step = "run_pc2_readiness"
    if not next_step and status.startswith("direct_ip_invalid:worker_url_not_private"):
        next_step = NEXT_STEP_BY_DEPLOYMENT_STATUS["not_two_machine"]
    if not next_step and status.startswith("direct_ip_invalid:worker_url_not_allowed"):
        next_step = "use_ssh_tunnel_or_https_or_rerun_with_allow_insecure_http"
    if not next_step and status.startswith("direct_ip_invalid:worker_url_insecure_http"):
        next_step = "use_ssh_tunnel_or_https_or_rerun_with_allow_insecure_http"
    if not next_step and status.startswith("direct_ip_invalid:"):
        next_step = "run_direct_ip_check"
    if not next_step and status.startswith("reboot_recovery_invalid:"):
        next_step = NEXT_STEP_BY_DEPLOYMENT_STATUS["reboot_recovery_not_ready"]
    if not next_step and status.startswith("post_reboot_invalid:"):
        next_step = NEXT_STEP_BY_DEPLOYMENT_STATUS["post_reboot_not_ready"]
    return next_step


def print_next_step(code: str) -> None:
    print(f"next_step={code}")


def print_next_step_for_deployment_status(message: str) -> None:
    next_step = next_step_for_deployment_status(message)
    if next_step:
        print_next_step(next_step)
