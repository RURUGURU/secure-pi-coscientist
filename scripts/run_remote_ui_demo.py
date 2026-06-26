from __future__ import annotations

import argparse
import os
import shlex
from pathlib import Path
from urllib.parse import urlparse

from pi_agent.network import validate_worker_url
from pi_agent.remote.client import RemoteWorkerClient, RemoteWorkerError
from pi_agent.web.server import run_server


def _parse_env_file(path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, raw_value = line.split("=", 1)
        key = key.strip()
        if not key:
            continue
        try:
            parts = shlex.split(raw_value, posix=True)
        except ValueError:
            parts = []
        values[key] = parts[0] if parts else raw_value.strip().strip("'\"")
    return values


def _resolve_worker_url(args: argparse.Namespace, env_values: dict[str, str]) -> str:
    explicit = args.worker_url.strip()
    if explicit.strip():
        return explicit.strip().rstrip("/")

    host = (
        args.worker_host
        or env_values.get("PI_AGENT_PC2_BIND_HOST", "")
        or ""
    ).strip()
    port = (
        str(args.worker_port or "")
        or env_values.get("PI_AGENT_WORKER_PORT", "")
        or "9000"
    ).strip()
    if host:
        return f"http://{host}:{port}"

    explicit = os.environ.get("PI_WORKER_URL", "")
    if explicit.strip():
        return explicit.strip().rstrip("/")

    host = os.environ.get("PI_AGENT_PC2_BIND_HOST", "").strip()
    port = os.environ.get("PI_AGENT_WORKER_PORT", "9000").strip()
    if host:
        return f"http://{host}:{port}"
    return ""


def _resolve_worker_token(args: argparse.Namespace, env_values: dict[str, str]) -> str:
    return (
        args.worker_token
        or env_values.get("PI_AGENT_WORKER_TOKEN", "")
        or os.environ.get("PI_AGENT_WORKER_TOKEN", "")
    ).strip()


def _endpoint_kind(worker_url: str) -> str:
    parsed = urlparse(worker_url)
    host = parsed.hostname or ""
    if host.startswith("127.") or host == "localhost":
        return "loopback"
    if host.startswith("100."):
        return "private_overlay_ipv4"
    return "private_worker"


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the PI Agent Web UI connected to a remote PC2 secure worker.")
    parser.add_argument("--host", default="127.0.0.1", help="PC1 Web UI bind host.")
    parser.add_argument("--port", type=int, default=8765, help="PC1 Web UI port.")
    parser.add_argument("--output-root", default="runs/remote_ui_demo", help="Output directory for public goal state.")
    parser.add_argument("--worker-url", default="", help="PC2 worker base URL, for example http://100.x.y.z:9000.")
    parser.add_argument("--worker-host", default="", help="PC2 worker numeric IP. Used when --worker-url is omitted.")
    parser.add_argument("--worker-port", type=int, default=0, help="PC2 worker port. Used with --worker-host.")
    parser.add_argument(
        "--worker-env-file",
        default=os.environ.get("PI_AGENT_PC2_ENV_FILE", ""),
        help="Optional PC2 worker.env copied to PC1. Token is read but never printed.",
    )
    parser.add_argument("--worker-token", default="", help="PC2 worker token. Prefer env file or PI_AGENT_WORKER_TOKEN.")
    parser.add_argument("--web-token", default=os.environ.get("PI_AGENT_WEB_TOKEN", ""), help="Optional PC1 Web API token.")
    parser.add_argument("--skip-worker-check", action="store_true", help="Start UI without checking PC2 health first.")
    parser.add_argument("--check-only", action="store_true", help="Validate remote worker configuration and exit before starting Web UI.")
    args = parser.parse_args()

    env_values: dict[str, str] = {}
    if args.worker_env_file:
        env_path = Path(args.worker_env_file).expanduser()
        if not env_path.exists():
            print("remote_ui_demo=failed")
            print("error=worker_env_file_not_found")
            return 2
        env_values = _parse_env_file(env_path)

    worker_url = _resolve_worker_url(args, env_values)
    worker_token = _resolve_worker_token(args, env_values)
    if not worker_url:
        print("remote_ui_demo=failed")
        print("error=missing_worker_url")
        return 2
    if not worker_token:
        print("remote_ui_demo=failed")
        print("error=missing_worker_token")
        return 2
    try:
        validate_worker_url(worker_url)
    except ValueError:
        print("remote_ui_demo=failed")
        print("error=worker_url_not_private")
        return 2

    # [SECURITY][Risk:High][Scope:pc1_worker_auth]
    # The token is copied into process env for the Web API client only. This
    # script prints derived worker readiness fields, never the token or env-file
    # path, so operator screenshots stay public-safe.
    os.environ["PI_WORKER_URL"] = worker_url
    os.environ["PI_AGENT_WORKER_TOKEN"] = worker_token
    if args.web_token:
        os.environ["PI_AGENT_WEB_TOKEN"] = args.web_token

    if not args.skip_worker_check:
        try:
            worker_health = RemoteWorkerClient(worker_url, token=worker_token, timeout_seconds=5.0).health()
        except RemoteWorkerError as exc:
            print("remote_ui_demo=failed")
            print(f"error={exc.code}")
            return 3
        print("worker_health=" + str(worker_health.get("status", "unknown")))
        registry = worker_health.get("registry") if isinstance(worker_health.get("registry"), dict) else {}
        llm = worker_health.get("llm") if isinstance(worker_health.get("llm"), dict) else {}
        print("worker_commands=" + str(worker_health.get("command_count", 0)))
        print("worker_registry_manifests=" + str(registry.get("dataset_manifest_count", 0)))
        print("worker_llm=" + str(llm.get("status", "unknown")))

    display_host = "127.0.0.1" if args.host in {"0.0.0.0", "::"} else args.host
    if args.check_only:
        print("remote_ui_demo_check=ok")
        print(f"worker_endpoint_kind={_endpoint_kind(worker_url)}")
        return 0

    print("remote_ui_demo=started")
    print(f"web_url=http://{display_host}:{args.port}")
    print(f"worker_endpoint_kind={_endpoint_kind(worker_url)}")
    print("next_steps=Open web_url -> Check PC2 -> Run Guided Demo -> Final Report")
    try:
        run_server(host=args.host, port=args.port, output_root=args.output_root)
    except ValueError as exc:
        if str(exc) == "web_token_required_for_non_loopback_bind":
            print("remote_ui_demo=failed")
            print("error=web_token_required_for_non_loopback_bind")
            return 2
        raise
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
