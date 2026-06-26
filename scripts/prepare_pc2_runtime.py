from __future__ import annotations

import argparse
import shutil
import stat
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
    parser.add_argument("--overwrite-service", action="store_true", help="Replace the user service file if it exists.")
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
    env_status = _write_if_missing(env_target, env_template.read_text(encoding="utf-8"), mode=stat.S_IRUSR | stat.S_IWUSR)

    user_systemd_dir.mkdir(parents=True, exist_ok=True)
    service_target = user_systemd_dir / "pi-agent-worker.service"
    if service_target.exists() and args.overwrite_service:
        shutil.copyfile(service_template, service_target)
        service_status = "replaced"
    else:
        service_status = _write_if_missing(service_target, service_template.read_text(encoding="utf-8"))

    print("pc2_runtime_prepare=ok")
    print(f"runtime_dir={runtime_dir}")
    print(f"worker_env={env_status}")
    print(f"user_service={service_status}")
    print("next_step=edit_runtime_worker_env")
    print(f"edit_file={env_target}")
    print("next_step=systemctl_user_daemon_reload")
    print("command=systemctl --user daemon-reload")
    print("command=systemctl --user enable --now pi-agent-worker.service")
    print("command=systemctl --user status pi-agent-worker.service")
    return 0


if __name__ == "__main__":
    sys.exit(main())
