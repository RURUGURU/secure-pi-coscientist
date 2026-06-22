from __future__ import annotations

import argparse
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
import urllib.request


ROOT = Path(__file__).resolve().parents[1]
LOCAL_TOKEN = "local-contract-check-token"


def _pick_port(requested_port: int) -> int:
    if requested_port != 0:
        return requested_port
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _public_env() -> dict[str, str]:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(ROOT / "src")
    env["PI_AGENT_WORKER_TOKEN"] = LOCAL_TOKEN
    env["PI_ALLOWED_CLIENTS"] = "127.0.0.1"
    env["LLAMA_CPP_BASE_URL"] = "http://127.0.0.1:9"
    env["LLAMA_CPP_MODEL"] = "loopback-contract-check-unavailable"
    env.pop("PI_WORKER_URL", None)
    return env


def _run_public_command(args: list[str], *, env: dict[str, str], timeout: float = 30.0) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, *args],
        cwd=ROOT,
        env=env,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
        timeout=timeout,
    )


def _wait_for_worker(worker_url: str, timeout_seconds: float) -> bool:
    deadline = time.time() + timeout_seconds
    health_url = f"{worker_url}/api/health"
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(health_url, timeout=1.0) as response:
                if 200 <= response.status < 300:
                    return True
        except OSError:
            time.sleep(0.1)
    return False


def _print_checked_stdout(result: subprocess.CompletedProcess[str]) -> None:
    if result.stdout:
        print(result.stdout.rstrip())


def _artifact_paths() -> tuple[Path, Path, Path]:
    return (
        ROOT / "examples" / "synthetic_fundus_manifest.csv",
        ROOT / "examples" / "synthetic_metrics.json",
        ROOT / "examples" / "public_report_artifact.json",
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Run a loopback PI Agent worker/client/report contract check.")
    parser.add_argument("--port", type=int, default=0, help="Loopback worker port. Use 0 to auto-select a free port.")
    parser.add_argument("--output-root", default="runs/loopback_contract_check", help="Directory for public loopback contract-check evidence JSON files.")
    parser.add_argument("--session-id", default="local-check-001", help="Public loopback contract-check session id.")
    parser.add_argument("--timeout", type=float, default=10.0)
    args = parser.parse_args()

    if not (0 <= args.port <= 65535):
        print("loopback_contract_check=failed")
        print("error=invalid_port")
        return 2

    manifest, metrics, public_artifact = _artifact_paths()
    for path in (manifest, metrics, public_artifact):
        if not path.exists():
            print("loopback_contract_check=failed")
            print("error=missing_example_artifact")
            return 2

    output_root = Path(args.output_root)
    output_root.mkdir(parents=True, exist_ok=True)
    pc2_evidence = output_root / "pc2_readiness.json"
    direct_evidence = output_root / "direct_ip_evidence.json"
    port = _pick_port(args.port)
    worker_url = f"http://127.0.0.1:{port}"
    env = _public_env()

    print("loopback_contract_check=started")
    worker = subprocess.Popen(
        [
            sys.executable,
            "scripts/run_secure_worker.py",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--allow-client",
            "127.0.0.1",
            "--dataset-manifest",
            f"synthetic-demo={manifest}",
            "--metrics-file",
            f"baseline-metrics={metrics}",
            "--public-artifact",
            f"pub-report-abc123={public_artifact}",
        ],
        cwd=ROOT,
        env=env,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    try:
        if not _wait_for_worker(worker_url, args.timeout):
            print("loopback_contract_check=failed")
            print("error=worker_start_timeout")
            return 3

        readiness = _run_public_command(
            [
                "scripts/check_pc2_readiness.py",
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
                "--allow-client",
                "127.0.0.1",
                "--dataset-manifest",
                f"synthetic-demo={manifest}",
                "--metrics-file",
                f"baseline-metrics={metrics}",
                "--public-artifact",
                f"pub-report-abc123={public_artifact}",
                "--check-llm",
                "--session-id",
                args.session_id,
                "--evidence-out",
                str(pc2_evidence),
            ],
            env=env,
        )
        _print_checked_stdout(readiness)
        if readiness.returncode != 0:
            print("loopback_contract_check=failed")
            print("error=pc2_readiness_failed")
            return readiness.returncode

        direct = _run_public_command(
            [
                "scripts/check_direct_ip.py",
                "--worker-url",
                worker_url,
                "--run-check",
                "--check-llm",
                "--manifest-id",
                "synthetic-demo",
                "--artifact-id",
                "pub-report-abc123",
                "--session-id",
                args.session_id,
                "--evidence-out",
                str(direct_evidence),
            ],
            env=env,
        )
        _print_checked_stdout(direct)
        if direct.returncode != 0:
            print("loopback_contract_check=failed")
            print("error=direct_ip_check_failed")
            return direct.returncode

        go_no_go = _run_public_command(
            [
                "scripts/pi_agent_go_no_go.py",
                "--pc2-readiness",
                str(pc2_evidence),
                "--direct-ip",
                str(direct_evidence),
            ],
            env=env,
        )
        _print_checked_stdout(go_no_go)
        if go_no_go.returncode == 0:
            print("loopback_contract_check=failed")
            print("error=unexpected_real_deployment_ready")
            return 6

        print("pc2_readiness_evidence=pc2_readiness.json")
        print("direct_ip_evidence=direct_ip_evidence.json")
        print("go_no_go_status=expected_not_ready")
        print("next_step=run_on_real_pc2_private_ip")
        print("loopback_contract_check=ok")
        return 0
    finally:
        worker.terminate()
        try:
            worker.wait(timeout=5)
        except subprocess.TimeoutExpired:
            worker.kill()
            worker.wait(timeout=5)


if __name__ == "__main__":
    raise SystemExit(main())
