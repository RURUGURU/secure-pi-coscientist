from __future__ import annotations

import argparse
from datetime import datetime, timezone
import getpass
import json
from pathlib import Path
import re
import subprocess
import sys

from evidence_common import is_optional_public_session_id


READY_RESTART_POLICIES = {"always", "unless-stopped"}


def _run(command: list[str]) -> tuple[int, str]:
    result = subprocess.run(command, text=True, capture_output=True, check=False)
    output = (result.stdout or result.stderr or "").strip()
    return result.returncode, output


def _status_from_command(command: list[str]) -> str:
    code, output = _run(command)
    if code != 0:
        return "unknown"
    return output.splitlines()[0].strip() if output else "unknown"


def _linger_status() -> str:
    output = _status_from_command(["loginctl", "show-user", getpass.getuser(), "-p", "Linger"])
    match = re.search(r"Linger=(yes|no)", output)
    return match.group(1) if match else "unknown"


def _docker_status(container: str) -> dict[str, str]:
    code, output = _run(
        [
            "docker",
            "inspect",
            "-f",
            "container={{.Name}} restart={{.HostConfig.RestartPolicy.Name}} state={{.State.Status}} health={{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}",
            container,
        ]
    )
    fields = {"restart": "unknown", "state": "unknown", "health": "unknown"}
    if code != 0:
        return fields
    for item in output.split():
        if "=" not in item:
            continue
        key, value = item.split("=", 1)
        if key in fields:
            fields[key] = value
    return fields


def _login_summary() -> dict[str, int]:
    code, output = _run(["who"])
    if code != 0 or not output:
        return {
            "active_login_sessions_count": 0,
            "current_user_login_sessions_count": 0,
            "other_user_login_sessions_count": 0,
            "tmux_login_sessions_count": 0,
        }

    current_user = getpass.getuser()
    active_count = 0
    current_user_count = 0
    other_user_count = 0
    tmux_count = 0
    for line in output.splitlines():
        if not line.strip():
            continue
        active_count += 1
        user = line.split(maxsplit=1)[0]
        if user == current_user:
            current_user_count += 1
        else:
            other_user_count += 1
        if "tmux(" in line:
            tmux_count += 1

    return {
        "active_login_sessions_count": active_count,
        "current_user_login_sessions_count": current_user_count,
        "other_user_login_sessions_count": other_user_count,
        "tmux_login_sessions_count": tmux_count,
    }


def _write_evidence(path: str | None, payload: dict[str, object]) -> None:
    if not path:
        return
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
    print(f"evidence_out={target.name}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Check PC2 reboot recovery prerequisites without printing secrets or paths.")
    parser.add_argument("--service", default="pi-agent-worker.service", help="User systemd worker service name.")
    parser.add_argument("--container", default="pi-agent-llama-gpu", help="llama.cpp Docker container name.")
    parser.add_argument("--session-id", default="", help="Public evidence session id.")
    parser.add_argument("--evidence-out", help="Write public reboot recovery evidence JSON.")
    parser.add_argument(
        "--fail-on-active-logins",
        action="store_true",
        help="Fail when more than one login session is present. Useful before an actual reboot.",
    )
    args = parser.parse_args()

    if not is_optional_public_session_id(args.session_id):
        print("pc2_reboot_recovery=failed")
        print("error=invalid_session_id")
        return 2

    linger = _linger_status()
    service_enabled = _status_from_command(["systemctl", "--user", "is-enabled", args.service])
    service_active = _status_from_command(["systemctl", "--user", "is-active", args.service])
    docker = _docker_status(args.container)
    login_summary = _login_summary()
    login_count = login_summary["active_login_sessions_count"]
    has_extra_logins = login_count > 1
    reboot_safety_status = "not_ready" if has_extra_logins else "ready"

    checks = {
        "linger": linger == "yes",
        "worker_service_enabled": service_enabled == "enabled",
        "worker_service_active": service_active == "active",
        "llama_restart_policy": docker["restart"] in READY_RESTART_POLICIES,
        "llama_container_running": docker["state"] == "running",
        "llama_container_healthy": docker["health"] in {"healthy", "none"},
        "active_login_policy": not (args.fail_on_active_logins and has_extra_logins),
    }

    evidence: dict[str, object] = {
        "schema_version": 1,
        "session_id": args.session_id,
        "generated_at_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z"),
        "overall_status": "ok" if all(checks.values()) else "not_ready",
        "checks": checks,
        "worker": {
            "linger": linger,
            "service_enabled": service_enabled,
            "service_active": service_active,
        },
        "llama_cpp": docker,
        "operator_safety": {
            **login_summary,
            "extra_login_sessions_present": has_extra_logins,
            "reboot_safety_status": reboot_safety_status,
        },
        "public_payload_safe": True,
    }

    print(f"user_linger={linger}")
    print(f"worker_service_enabled={service_enabled}")
    print(f"worker_service_active={service_active}")
    print(f"llama_container_restart={docker['restart']}")
    print(f"llama_container_state={docker['state']}")
    print(f"llama_container_health={docker['health']}")
    print(f"active_login_sessions_count={login_count}")
    print(f"current_user_login_sessions_count={login_summary['current_user_login_sessions_count']}")
    print(f"other_user_login_sessions_count={login_summary['other_user_login_sessions_count']}")
    print(f"tmux_login_sessions_count={login_summary['tmux_login_sessions_count']}")
    print(f"extra_login_sessions_present={str(has_extra_logins).lower()}")
    print(f"reboot_safety={reboot_safety_status}")
    print(f"pc2_reboot_recovery={evidence['overall_status']}")
    _write_evidence(args.evidence_out, evidence)
    return 0 if evidence["overall_status"] == "ok" else 3


if __name__ == "__main__":
    sys.exit(main())
