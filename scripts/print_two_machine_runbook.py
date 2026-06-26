from __future__ import annotations

import argparse
import sys

from evidence_common import is_public_session_id


TOKEN_PLACEHOLDER = "<random-session-token>"
PC1_IP_PLACEHOLDER = "<pc1-private-ip>"
PC2_IP_PLACEHOLDER = "<pc2-private-ip>"
MANIFEST_PLACEHOLDER = "/absolute/path/on/pc2/manifest.csv"
RETINAMNIST_MANIFEST_PLACEHOLDER = "/absolute/path/on/pc2/public_retinamnist_manifest.csv"
METRICS_PLACEHOLDER = "/absolute/path/on/pc2/metrics.json"
PUBLIC_ARTIFACT_PLACEHOLDER = "/absolute/path/on/pc2/public_report.json"
PC1_TUNNEL_PORT = 19000


def _python_command(platform_name: str) -> str:
    if platform_name.lower().startswith("win"):
        return "py -3"
    return "python3"


def _set_env(platform_name: str, key: str, value: str) -> str:
    if platform_name.lower().startswith("win"):
        return f'$env:{key} = "{value}"'
    return f'export {key}="{value}"'


def _session_ref(platform_name: str) -> str:
    if platform_name.lower().startswith("win"):
        return "$env:PI_AGENT_SESSION_ID"
    return '"$PI_AGENT_SESSION_ID"'


def _allowed_clients_value() -> str:
    return f"{PC1_IP_PLACEHOLDER},{PC2_IP_PLACEHOLDER}"


def _arg(value: str) -> str:
    return f'"{value}"'


def _print_lines(lines: list[str]) -> None:
    for line in lines:
        print(line)


def _pc2_readiness_lines(platform_name: str, port: int, session_id: str) -> list[str]:
    py = _python_command(platform_name)
    manifest_registry = f"synthetic-demo={MANIFEST_PLACEHOLDER};retinamnist-public={RETINAMNIST_MANIFEST_PLACEHOLDER}"
    return [
        "step=1 pc2_readiness",
        _set_env(platform_name, "PI_AGENT_SESSION_ID", session_id),
        _set_env(platform_name, "PI_AGENT_WORKER_TOKEN", TOKEN_PLACEHOLDER),
        _set_env(platform_name, "PI_ALLOWED_CLIENTS", _allowed_clients_value()),
        _set_env(platform_name, "PI_DATASET_MANIFESTS", manifest_registry),
        _set_env(platform_name, "PI_METRICS_FILES", f"baseline-metrics={METRICS_PLACEHOLDER}"),
        _set_env(platform_name, "PI_PUBLIC_ARTIFACTS", f"pub-report-abc123={PUBLIC_ARTIFACT_PLACEHOLDER}"),
        _set_env(platform_name, "LLAMA_CPP_BASE_URL", "http://127.0.0.1:8080"),
        _set_env(platform_name, "LLAMA_CPP_MODEL", "qwen3.5-4b"),
        (
            f"{py} scripts/check_pc2_readiness.py --host {_arg(PC2_IP_PLACEHOLDER)} --port {port} "
            f"--allow-client {_arg(PC1_IP_PLACEHOLDER)} --allow-client {_arg(PC2_IP_PLACEHOLDER)} "
            f"--session-id {_session_ref(platform_name)} --require-llm "
            f"--evidence-out runs/direct_ip_check/pc2_readiness.json"
        ),
        (
            f"{py} scripts/validate_pc2_readiness_evidence.py "
            "runs/direct_ip_check/pc2_readiness.json --require-direct-bind --require-llm-ready"
        ),
    ]


def _pc2_worker_lines(platform_name: str, port: int) -> list[str]:
    py = _python_command(platform_name)
    manifest_registry = f"synthetic-demo={MANIFEST_PLACEHOLDER};retinamnist-public={RETINAMNIST_MANIFEST_PLACEHOLDER}"
    return [
        "step=2 pc2_worker",
        _set_env(platform_name, "PI_AGENT_WORKER_TOKEN", TOKEN_PLACEHOLDER),
        _set_env(platform_name, "PI_ALLOWED_CLIENTS", _allowed_clients_value()),
        _set_env(platform_name, "PI_DATASET_MANIFESTS", manifest_registry),
        _set_env(platform_name, "PI_METRICS_FILES", f"baseline-metrics={METRICS_PLACEHOLDER}"),
        _set_env(platform_name, "PI_PUBLIC_ARTIFACTS", f"pub-report-abc123={PUBLIC_ARTIFACT_PLACEHOLDER}"),
        _set_env(platform_name, "LLAMA_CPP_BASE_URL", "http://127.0.0.1:8080"),
        _set_env(platform_name, "LLAMA_CPP_MODEL", "qwen3.5-4b"),
        (
            f"{py} scripts/run_secure_worker.py --host {_arg(PC2_IP_PLACEHOLDER)} --port {port} "
            f"--allow-client {_arg(PC1_IP_PLACEHOLDER)} --allow-client {_arg(PC2_IP_PLACEHOLDER)}"
        ),
    ]


def _pc1_check_lines(platform_name: str, port: int, session_id: str) -> list[str]:
    py = _python_command(platform_name)
    worker_url = f"http://127.0.0.1:{PC1_TUNNEL_PORT}"
    return [
        "step=3 pc1_target_network_evidence",
        f'ssh -N -L 127.0.0.1:{PC1_TUNNEL_PORT}:{PC2_IP_PLACEHOLDER}:{port} "<pc2-user>@{PC2_IP_PLACEHOLDER}"',
        _set_env(platform_name, "PI_AGENT_SESSION_ID", session_id),
        _set_env(platform_name, "PI_AGENT_WORKER_TOKEN", TOKEN_PLACEHOLDER),
        (
            f"{py} scripts/check_direct_ip.py --worker-url {_arg(worker_url)} "
            f"--worker-identity-host {_arg(PC2_IP_PLACEHOLDER)} --worker-identity-port {port} "
            "--run-check --full-analysis --check-llm "
            "--manifest-id retinamnist-public --metrics-id baseline-metrics --artifact-id pub-report-abc123 "
            f"--session-id {_session_ref(platform_name)} "
            "--evidence-out runs/direct_ip_check/pc1_to_pc2_with_llm.json"
        ),
        (
            f"{py} scripts/validate_direct_ip_evidence.py "
            "runs/direct_ip_check/pc1_to_pc2_with_llm.json --require-non-loopback --require-llm-ready "
            "--require-secure-transport"
        ),
    ]


def _pc1_web_lines(platform_name: str, port: int) -> list[str]:
    py = _python_command(platform_name)
    worker_url = f"http://127.0.0.1:{PC1_TUNNEL_PORT}"
    return [
        "step=4 pc1_web_goal_loop",
        f'ssh -N -L 127.0.0.1:{PC1_TUNNEL_PORT}:{PC2_IP_PLACEHOLDER}:{port} "<pc2-user>@{PC2_IP_PLACEHOLDER}"',
        _set_env(platform_name, "PI_AGENT_WEB_TOKEN", TOKEN_PLACEHOLDER),
        _set_env(platform_name, "PI_AGENT_WORKER_TOKEN", TOKEN_PLACEHOLDER),
        f"{py} scripts/run_remote_ui_demo.py --worker-url {_arg(worker_url)} --host 127.0.0.1 --port 8765",
    ]


def _pc2_reboot_recovery_lines(platform_name: str, session_id: str) -> list[str]:
    py = _python_command(platform_name)
    return [
        "step=5 pc2_reboot_recovery_evidence",
        (
            f"{py} scripts/check_pc2_reboot_recovery.py --session-id {_arg(session_id)} "
            "--evidence-out runs/direct_ip_check/pc2_reboot_recovery.json"
        ),
    ]


def _post_reboot_direct_lines(platform_name: str, port: int, session_id: str) -> list[str]:
    py = _python_command(platform_name)
    worker_url = f"http://127.0.0.1:{PC1_TUNNEL_PORT}"
    return [
        "step=6 post_reboot_target_network_evidence",
        _set_env(platform_name, "PI_AGENT_WORKER_TOKEN", TOKEN_PLACEHOLDER),
        (
            f"{py} scripts/run_post_reboot_worker_smoke.py --worker-url {_arg(worker_url)} "
            f"--worker-identity-host {_arg(PC2_IP_PLACEHOLDER)} --worker-identity-port {port} "
            f"--session-id {_arg(session_id)} "
            "--evidence-out runs/direct_ip_check/pc1_post_reboot_direct.json"
        ),
    ]


def _go_no_go_lines(platform_name: str) -> list[str]:
    py = _python_command(platform_name)
    return [
        "step=7 final_go_no_go",
        (
            f"{py} scripts/pi_agent_go_no_go.py --pc2-readiness runs/direct_ip_check/pc2_readiness.json "
            "--direct-ip runs/direct_ip_check/pc1_to_pc2_with_llm.json "
            "--reboot-recovery runs/direct_ip_check/pc2_reboot_recovery.json "
            "--post-reboot-direct-ip runs/direct_ip_check/pc1_post_reboot_direct.json "
            "--require-reboot-recovery"
        ),
    ]


def main() -> int:
    parser = argparse.ArgumentParser(description="Print a public-safe split-PC PI Agent direct-IP runbook.")
    parser.add_argument("--pc1-platform", default="Linux", help="PC1 platform name: Linux, macOS, or Windows.")
    parser.add_argument("--pc2-platform", default="Linux", help="PC2 platform name: Linux, macOS, or Windows.")
    parser.add_argument("--port", type=int, default=9000)
    parser.add_argument("--session-id", default="demo-session-001", help="Public session id used by both evidence files.")
    args = parser.parse_args()

    if not is_public_session_id(args.session_id):
        print("error=invalid_session_id")
        return 2
    if args.port < 1 or args.port > 65535:
        print("error=invalid_port")
        return 2

    print("two_machine_runbook=direct_ip")
    print("transport_policy=ssh_tunnel_loopback_or_https_required_raw_http_diagnostic_only")
    print("token_policy=set_PI_AGENT_WORKER_TOKEN_on_each_machine_commands_read_it_from_env")
    print("address_policy=replace_placeholders_locally_do_not_commit_real_ip_tokens_or_paths")
    _print_lines(_pc2_readiness_lines(args.pc2_platform, args.port, args.session_id))
    _print_lines(_pc2_worker_lines(args.pc2_platform, args.port))
    _print_lines(_pc1_check_lines(args.pc1_platform, args.port, args.session_id))
    _print_lines(_pc1_web_lines(args.pc1_platform, args.port))
    _print_lines(_pc2_reboot_recovery_lines(args.pc2_platform, args.session_id))
    _print_lines(_post_reboot_direct_lines(args.pc1_platform, args.port, args.session_id))
    _print_lines(_go_no_go_lines(args.pc1_platform))
    return 0


if __name__ == "__main__":
    sys.exit(main())
