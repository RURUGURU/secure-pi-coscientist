from __future__ import annotations

import argparse
import re
import secrets
import stat
import subprocess
import sys
from pathlib import Path


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[1]


def _write_if_missing(target: Path, content: str, *, mode: int | None = None) -> str:
    if target.exists():
        return "exists"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    if mode is not None:
        target.chmod(mode)
    return "created"


def _replace_env_value(content: str, name: str, value: str) -> str:
    line = f"{name}={value}"
    pattern = re.compile(rf"^{re.escape(name)}=.*$", re.MULTILINE)
    if pattern.search(content):
        return pattern.sub(line, content)
    return f"{content.rstrip()}\n{line}\n"


def _single_quote(value: str) -> str:
    return "'" + value.replace("'", "'\"'\"'") + "'"


def _default_registry_values(repo_dir: Path) -> dict[str, str]:
    return {
        "PI_DATASET_MANIFESTS": _single_quote(
            ";".join(
                [
                    f"synthetic-demo={repo_dir / 'examples' / 'synthetic_fundus_manifest.csv'}",
                    f"retinamnist-public={repo_dir / 'examples' / 'public_retinamnist_manifest.csv'}",
                ]
            )
        ),
        "PI_METRICS_FILES": f"baseline-metrics={repo_dir / 'examples' / 'synthetic_metrics.json'}",
        "PI_PUBLIC_ARTIFACTS": f"pub-report-abc123={repo_dir / 'examples' / 'public_report_artifact.json'}",
    }


def _render_worker_env(
    template: str,
    *,
    repo_dir: Path,
    python_path: str,
    bind_host: str,
    allowed_client: str,
    generate_token: bool,
    with_example_registry: bool,
) -> str:
    content = template
    content = _replace_env_value(content, "PI_AGENT_REPO_DIR", str(repo_dir))
    content = _replace_env_value(content, "PI_AGENT_PYTHON", python_path)
    content = _replace_env_value(content, "HF_CACHE_DIR", str(repo_dir / ".cache" / "huggingface"))
    if bind_host:
        content = _replace_env_value(content, "PI_AGENT_PC2_BIND_HOST", bind_host)
    if allowed_client:
        content = _replace_env_value(content, "PI_ALLOWED_CLIENTS", allowed_client)
    if generate_token:
        # [SECURITY][Risk:High][Scope:pc2_worker_auth]
        # The generated token is written only into the local private env-file
        # and is never printed. Passing it as a CLI flag would leak it through
        # shell history and process argv on shared lab machines.
        content = _replace_env_value(content, "PI_AGENT_WORKER_TOKEN", secrets.token_urlsafe(32))
    if with_example_registry:
        for name, value in _default_registry_values(repo_dir).items():
            content = _replace_env_value(content, name, value)
    return content


def _render_user_service(template: str, *, repo_dir: Path, runtime_dir: Path) -> str:
    content = template.replace("%h/secure-pi-coscientist/.runtime/worker.env", str(runtime_dir / "worker.env"))
    content = content.replace("%h/secure-pi-coscientist", str(repo_dir))
    return content


def _run_systemctl(args: list[str], *, dry_run: bool) -> str:
    command = ["systemctl", "--user", *args]
    if dry_run:
        return "skipped_dry_run:" + " ".join(command)
    result = subprocess.run(command, text=True, capture_output=True, check=False)
    if result.returncode != 0:
        message = (result.stderr or result.stdout or "systemctl_failed").strip().splitlines()[0]
        raise RuntimeError(f"systemctl_failed:{message}")
    return "ok:" + " ".join(command)


def main() -> int:
    parser = argparse.ArgumentParser(description="Prepare a PC2 user-service runtime folder without sudo.")
    parser.add_argument("--repo-dir", default=str(_repo_root()), help="Secure PI Co-Scientist checkout on PC2.")
    parser.add_argument(
        "--runtime-dir",
        default="",
        help="Runtime directory. Defaults to <repo-dir>/.runtime.",
    )
    parser.add_argument(
        "--user-systemd-dir",
        default="",
        help="User systemd directory. Defaults to ~/.config/systemd/user.",
    )
    parser.add_argument("--bind-host", default="", help="PC2 private bind IP to write into worker.env.")
    parser.add_argument("--allowed-client", default="", help="PC1 private IP allowlist value to write into worker.env.")
    parser.add_argument(
        "--python-path",
        default=sys.executable,
        help="Python interpreter used by the worker service. Defaults to the interpreter running this script.",
    )
    parser.add_argument("--generate-token", action="store_true", help="Generate PI_AGENT_WORKER_TOKEN in worker.env without printing it.")
    parser.add_argument(
        "--with-example-registry",
        action="store_true",
        help="Write example synthetic/RetinaMNIST registry mappings using this repo path.",
    )
    parser.add_argument("--overwrite-env", action="store_true", help="Replace worker.env if it already exists.")
    parser.add_argument("--overwrite-service", action="store_true", help="Replace the user service file if it exists.")
    parser.add_argument("--enable-user-service", action="store_true", help="Run systemctl --user enable after writing files.")
    parser.add_argument("--start-user-service", action="store_true", help="Run systemctl --user enable --now after writing files.")
    parser.add_argument("--dry-run-systemctl", action="store_true", help="Print systemctl actions without executing them.")
    args = parser.parse_args()

    repo_dir = Path(args.repo_dir).expanduser().resolve()
    runtime_dir = Path(args.runtime_dir).expanduser().resolve() if args.runtime_dir else repo_dir / ".runtime"
    user_systemd_dir = (
        Path(args.user_systemd_dir).expanduser().resolve()
        if args.user_systemd_dir
        else Path.home() / ".config" / "systemd" / "user"
    )

    env_template = repo_dir / "deploy" / "pc2" / ".env.example"
    service_template = repo_dir / "deploy" / "pc2" / "pi-agent-worker.user.service"
    if not env_template.exists() or not service_template.exists():
        print("error=missing_pc2_templates")
        return 2

    runtime_dir.mkdir(parents=True, exist_ok=True)
    env_target = runtime_dir / "worker.env"
    env_content = _render_worker_env(
        env_template.read_text(encoding="utf-8"),
        repo_dir=repo_dir,
        python_path=args.python_path.strip() or sys.executable,
        bind_host=args.bind_host.strip(),
        allowed_client=args.allowed_client.strip(),
        generate_token=args.generate_token,
        with_example_registry=args.with_example_registry,
    )
    if env_target.exists() and args.overwrite_env:
        env_target.write_text(env_content, encoding="utf-8")
        env_target.chmod(stat.S_IRUSR | stat.S_IWUSR)
        env_status = "replaced"
    else:
        env_status = _write_if_missing(env_target, env_content, mode=stat.S_IRUSR | stat.S_IWUSR)

    user_systemd_dir.mkdir(parents=True, exist_ok=True)
    service_target = user_systemd_dir / "pi-agent-worker.service"
    service_content = _render_user_service(service_template.read_text(encoding="utf-8"), repo_dir=repo_dir, runtime_dir=runtime_dir)
    if service_target.exists() and args.overwrite_service:
        service_target.write_text(service_content, encoding="utf-8")
        service_status = "replaced"
    else:
        service_status = _write_if_missing(service_target, service_content)

    print("pc2_runtime_prepare=ok")
    print(f"runtime_dir={runtime_dir}")
    print(f"worker_env={env_status}")
    print(f"user_service={service_status}")
    print(f"service_file={service_target}")
    # Only report a freshly generated token when worker.env was actually written
    # this run. An existing, untouched worker.env keeps its previous token.
    token_written = bool(args.generate_token) and env_status in {"created", "replaced"}
    print(f"env_has_generated_token={str(token_written).lower()}")
    print(f"env_has_example_registry={str(args.with_example_registry).lower()}")
    print("next_step=edit_runtime_worker_env")
    print(f"edit_file={env_target}")
    print("next_step=systemctl_user_daemon_reload")
    print("command=systemctl --user daemon-reload")
    print("command=systemctl --user enable --now pi-agent-worker.service")
    print("command=systemctl --user status pi-agent-worker.service")
    try:
        if args.enable_user_service or args.start_user_service:
            print("systemctl_daemon_reload=" + _run_systemctl(["daemon-reload"], dry_run=args.dry_run_systemctl))
        if args.start_user_service:
            print("systemctl_enable_now=" + _run_systemctl(["enable", "--now", "pi-agent-worker.service"], dry_run=args.dry_run_systemctl))
        elif args.enable_user_service:
            print("systemctl_enable=" + _run_systemctl(["enable", "pi-agent-worker.service"], dry_run=args.dry_run_systemctl))
    except RuntimeError as exc:
        print("pc2_runtime_prepare=systemctl_failed")
        print(f"error={exc}")
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
