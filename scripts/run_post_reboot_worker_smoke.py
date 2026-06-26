from __future__ import annotations

import argparse
import os
from pathlib import Path
import subprocess
import sys

from evidence_common import is_optional_public_session_id
from pi_agent.network import allow_insecure_worker_http_from_env
from run_remote_ui_demo import _parse_connection_env_file, _resolve_worker_token, _resolve_worker_url


def _print(line: str) -> None:
    print(line, flush=True)


def _run_step(command: list[str], env: dict[str, str]) -> int:
    result = subprocess.run(command, text=True, env=env, check=False)
    return result.returncode


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Run a public-safe PC1 smoke after a PC2 reboot or reboot-recovery maintenance window."
    )
    parser.add_argument(
        "--connection-env-file",
        default=os.environ.get("PI_AGENT_PC1_CONNECTION_ENV_FILE", ""),
        help="PC1-only connection env file containing PI_WORKER_URL and PI_AGENT_WORKER_TOKEN.",
    )
    parser.add_argument(
        "--worker-env-file",
        default="",
        help="Deprecated alias for --connection-env-file. PC2 worker.env files are rejected.",
    )
    parser.add_argument("--worker-url", default="", help="PC2 worker base URL, for example SSH tunnel http://127.0.0.1:19000.")
    parser.add_argument("--worker-host", default="", help="PC2 worker numeric IP. Used when --worker-url is omitted.")
    parser.add_argument("--worker-port", type=int, default=0, help="PC2 worker port. Used with --worker-host.")
    parser.add_argument("--worker-identity-host", default="", help="Private PC2 target host for SSH tunnel evidence identity matching.")
    parser.add_argument("--worker-identity-port", type=int, default=0, help="Private PC2 target port for SSH tunnel evidence identity matching.")
    parser.add_argument("--worker-token", default="", help="PC2 worker token. Prefer env file or PI_AGENT_WORKER_TOKEN.")
    parser.add_argument(
        "--allow-insecure-http",
        action="store_true",
        help="Permit non-loopback plain HTTP worker URLs. Prefer SSH tunnel loopback or HTTPS/TLS.",
    )
    parser.add_argument("--session-id", default="post-reboot-smoke", help="Public session id for evidence files.")
    parser.add_argument("--manifest-id", default="retinamnist-public")
    parser.add_argument("--metrics-id", default="baseline-metrics")
    parser.add_argument("--artifact-id", default="pub-report-abc123")
    parser.add_argument("--timeout", default=os.environ.get("PI_WORKER_TIMEOUT_SECONDS", "60"))
    parser.add_argument(
        "--evidence-out",
        default="",
        help="Optional direct-IP evidence JSON path. Defaults to runs/direct_ip_check/<session-id>_post_reboot_direct.json.",
    )
    args = parser.parse_args()

    if not is_optional_public_session_id(args.session_id):
        _print("post_reboot_worker_smoke=failed")
        _print("error=invalid_session_id")
        return 2

    env_values: dict[str, str] = {}
    env_path: Path | None = None
    connection_env_file = args.connection_env_file or args.worker_env_file
    if connection_env_file:
        env_path = Path(connection_env_file).expanduser()
        if not env_path.exists():
            _print("post_reboot_worker_smoke=failed")
            _print("error=connection_env_file_not_found")
            return 2
        try:
            env_values = _parse_connection_env_file(env_path)
        except ValueError as exc:
            _print("post_reboot_worker_smoke=failed")
            _print(f"error={exc}")
            return 2

    worker_url = _resolve_worker_url(args, env_values)
    worker_token = _resolve_worker_token(args, env_values)
    if not worker_url:
        _print("post_reboot_worker_smoke=failed")
        _print("error=missing_worker_url")
        return 2
    if not worker_token:
        _print("post_reboot_worker_smoke=failed")
        _print("error=missing_worker_token")
        return 2
    allow_insecure_http = args.allow_insecure_http or allow_insecure_worker_http_from_env()

    timeout = str(env_values.get("PI_WORKER_TIMEOUT_SECONDS") or args.timeout)
    identity_host = (args.worker_identity_host or env_values.get("PI_WORKER_IDENTITY_HOST", "")).strip()
    identity_port = int(args.worker_identity_port or env_values.get("PI_WORKER_IDENTITY_PORT", "0") or 0)
    evidence_out = args.evidence_out or f"runs/direct_ip_check/{args.session_id}_post_reboot_direct.json"
    env = dict(os.environ)
    env["PI_AGENT_WORKER_TOKEN"] = worker_token
    env["PI_WORKER_TIMEOUT_SECONDS"] = timeout
    if allow_insecure_http:
        env["PI_AGENT_ALLOW_INSECURE_HTTP"] = "1"

    _print("post_reboot_worker_smoke=started")
    _print("step=remote_ui_preflight")
    ui_command = [
        sys.executable,
        "scripts/run_remote_ui_demo.py",
        "--check-only",
    ]
    if env_path is not None:
        ui_command.extend(["--connection-env-file", str(env_path)])
    else:
        ui_command.extend(["--worker-url", worker_url])
    if allow_insecure_http:
        ui_command.append("--allow-insecure-http")
    ui_code = _run_step(
        ui_command,
        env,
    )
    if ui_code != 0:
        _print("post_reboot_worker_smoke=failed")
        _print("error=remote_ui_preflight_failed")
        return ui_code

    _print("step=direct_worker_contract")
    direct_code = _run_step(
        [
            sys.executable,
            "scripts/check_direct_ip.py",
            "--worker-url",
            worker_url,
            *(["--worker-identity-host", identity_host, "--worker-identity-port", str(identity_port)] if identity_host else []),
            *(["--allow-insecure-http"] if allow_insecure_http else []),
            "--run-check",
            "--full-analysis",
            "--check-llm",
            "--manifest-id",
            args.manifest_id,
            "--metrics-id",
            args.metrics_id,
            "--artifact-id",
            args.artifact_id,
            "--session-id",
            args.session_id,
            "--evidence-out",
            evidence_out,
        ],
        env,
    )
    if direct_code != 0:
        _print("post_reboot_worker_smoke=failed")
        _print("error=direct_worker_contract_failed")
        return direct_code

    _print("post_reboot_worker_smoke=ok")
    _print("next_step=run_pc2_readiness_and_go_no_go")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
