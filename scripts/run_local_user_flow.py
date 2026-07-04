from __future__ import annotations

import argparse
import json
import os
import secrets
import threading
import time
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Any

from pi_agent.resources import runtime_resource_path
from pi_agent.web.server import make_handler
from pi_agent.worker.server import make_worker_handler


ROOT = runtime_resource_path()


def _json_request(
    method: str,
    url: str,
    payload: dict[str, Any] | None = None,
    *,
    token: str | None = None,
    timeout: float = 5.0,
) -> tuple[int, dict[str, Any]]:
    body = None
    headers = {"Accept": "application/json"}
    if payload is not None:
        body = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read().decode("utf-8")
            return int(response.status), json.loads(raw) if raw else {}
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8")
        return int(exc.code), json.loads(raw) if raw else {}


def _wait_for_health(url: str, *, token: str | None = None, timeout_seconds: float = 5.0) -> bool:
    deadline = time.time() + timeout_seconds
    while time.time() < deadline:
        try:
            status, payload = _json_request("GET", url, token=token, timeout=1.0)
            if 200 <= status < 300 and payload.get("status") == "ok":
                return True
        except (OSError, json.JSONDecodeError):
            time.sleep(0.1)
    return False


def _set_or_clear_env(name: str, value: str | None) -> None:
    if value is None:
        os.environ.pop(name, None)
    else:
        os.environ[name] = value


class LocalUserFlowServers:
    def __init__(
        self,
        *,
        host: str,
        web_port: int,
        worker_port: int,
        output_root: Path,
        web_token: str | None,
    ) -> None:
        self.host = host
        self.web_port = web_port
        self.worker_port = worker_port
        self.output_root = output_root
        self.web_token = web_token
        self.worker_token = secrets.token_urlsafe(24)
        self._old_env = {
            "PI_WORKER_URL": os.environ.get("PI_WORKER_URL"),
            "PI_AGENT_WORKER_TOKEN": os.environ.get("PI_AGENT_WORKER_TOKEN"),
            "PI_AGENT_WEB_TOKEN": os.environ.get("PI_AGENT_WEB_TOKEN"),
        }
        self.worker_server: ThreadingHTTPServer | None = None
        self.web_server: ThreadingHTTPServer | None = None
        self.worker_thread: threading.Thread | None = None
        self.web_thread: threading.Thread | None = None
        self.web_port_fallback = False

    def start(self) -> None:
        manifest = ROOT / "examples" / "synthetic_fundus_manifest.csv"
        retinamnist_manifest = ROOT / "examples" / "public_retinamnist_manifest.csv"
        metrics = ROOT / "examples" / "synthetic_metrics.json"
        public_artifact = ROOT / "examples" / "public_report_artifact.json"
        for path in (manifest, retinamnist_manifest, metrics, public_artifact):
            if not path.exists():
                raise FileNotFoundError(f"missing required example file: {path.name}")

        worker_handler = make_worker_handler(
            token=self.worker_token,
            allowed_clients={"127.0.0.1"},
            dataset_manifests={"synthetic-demo": manifest, "retinamnist-public": retinamnist_manifest},
            metrics_files={"baseline-metrics": metrics},
            public_artifacts={"pub-report-abc123": public_artifact},
        )
        self.worker_server = ThreadingHTTPServer(("127.0.0.1", self.worker_port), worker_handler)
        worker_url = f"http://127.0.0.1:{self.worker_server.server_address[1]}"

        _set_or_clear_env("PI_WORKER_URL", worker_url)
        _set_or_clear_env("PI_AGENT_WORKER_TOKEN", self.worker_token)
        _set_or_clear_env("PI_AGENT_WEB_TOKEN", self.web_token)

        web_handler = make_handler(self.output_root)
        try:
            self.web_server = ThreadingHTTPServer((self.host, self.web_port), web_handler)
        except OSError:
            if self.web_port != 8765:
                raise
            self.web_server = ThreadingHTTPServer((self.host, 0), web_handler)
            self.web_port_fallback = True

        self.worker_thread = threading.Thread(target=self.worker_server.serve_forever, daemon=True)
        self.web_thread = threading.Thread(target=self.web_server.serve_forever, daemon=True)
        self.worker_thread.start()
        self.web_thread.start()

    @property
    def worker_url(self) -> str:
        if self.worker_server is None:
            raise RuntimeError("worker server is not started")
        return f"http://127.0.0.1:{self.worker_server.server_address[1]}"

    @property
    def web_url(self) -> str:
        if self.web_server is None:
            raise RuntimeError("web server is not started")
        display_host = "127.0.0.1" if self.host in {"0.0.0.0", "::"} else self.host
        return f"http://{display_host}:{self.web_server.server_address[1]}"

    def stop(self) -> None:
        for server, thread in ((self.web_server, self.web_thread), (self.worker_server, self.worker_thread)):
            if server is not None and thread is not None and thread.is_alive():
                server.shutdown()
            if server is not None:
                server.server_close()
        for thread in (self.web_thread, self.worker_thread):
            if thread is not None:
                thread.join(timeout=5)
        for name, value in self._old_env.items():
            _set_or_clear_env(name, value)


def _run_goal_self_check(web_url: str, *, web_token: str | None, worker_token: str) -> int:
    health_status, health_payload = _json_request("GET", f"{web_url}/api/health", token=web_token)
    if health_status != 200 or health_payload.get("status") != "ok":
        print("web_health=failed")
        return 4
    print("web_health=ok")

    goal_status, goal_payload = _json_request(
        "POST",
        f"{web_url}/api/goals",
        {
            "title": "Synthetic fundus review",
            "objective": "Review synthetic fundus evidence and produce a public-safe report.",
        },
        token=web_token,
    )
    if goal_status != 201:
        print("goal_created=failed")
        return 5
    goal_id = str(goal_payload["goal"]["goal_id"])
    print("goal_created=ok")

    propose_status, propose_payload = _json_request(
        "POST",
        f"{web_url}/api/goals/{goal_id}/messages",
        {
            "message": "Run the first dataset preflight before any hypothesis.",
            "command": "analyze_data",
            "command_args": {"manifest_id": "retinamnist-public"},
            "evidence_refs": ["operator-question"],
        },
        token=web_token,
    )
    if propose_status != 200:
        print("proposal_created=failed")
        return 6
    proposal = propose_payload["proposal"]
    step_id = str(proposal["step_id"])
    proposal_hash = str(proposal["proposal_hash"])
    print("proposal_created=ok")

    approve_status, _ = _json_request(
        "POST",
        f"{web_url}/api/goals/{goal_id}/approve-proposal",
        {"step_id": step_id, "proposal_hash": proposal_hash},
        token=web_token,
    )
    if approve_status != 200:
        print("proposal_approved=failed")
        return 7
    print("proposal_approved=ok")

    run_status, run_payload = _json_request(
        "POST",
        f"{web_url}/api/goals/{goal_id}/run-approved-step",
        {"step_id": step_id, "proposal_hash": proposal_hash},
        token=web_token,
    )
    if run_status != 200:
        print("approved_step_run=failed")
        return 8
    public_card = run_payload.get("worker_result", {}).get("public_card", {})
    if not isinstance(public_card, dict):
        print("approved_step_run=failed")
        return 8
    print(f"approved_step_run={public_card.get('status', 'unknown')}")

    if public_card.get("status") == "needs_review":
        ack_status, _ = _json_request(
            "POST",
            f"{web_url}/api/goals/{goal_id}/acknowledge-data-review",
            {"reason": "Reviewed public aggregate caveat in the local user flow."},
            token=web_token,
        )
        if ack_status != 200:
            print("data_review_acknowledged=failed")
            return 9
        print("data_review_acknowledged=ok")

    final_status, final_payload = _json_request(
        "POST",
        f"{web_url}/api/goals/{goal_id}/finalize-report",
        {"title": "Synthetic fundus public report"},
        token=web_token,
    )
    if final_status != 200 or final_payload.get("goal", {}).get("phase") != "completed":
        print("final_report=failed")
        return 10
    print("final_report=ok")

    events_status, events_payload = _json_request(
        "GET",
        f"{web_url}/api/goals/{goal_id}/events?cursor=0",
        token=web_token,
    )
    if events_status != 200:
        print("public_payload_safe=failed")
        return 11
    serialized_events = json.dumps(events_payload, ensure_ascii=False, sort_keys=True)
    forbidden = ("patient_id", "/private/synthetic", "/data/fundus", "demo-subject-001", "medmnist://", worker_token)
    if any(item in serialized_events for item in forbidden):
        print("public_payload_safe=False")
        return 12
    print("public_payload_safe=True")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Start a local Web UI plus a loopback secure worker for the user-facing PI Agent flow."
    )
    parser.add_argument("--host", default="127.0.0.1", help="Web UI bind host. Keep 127.0.0.1 for local use.")
    parser.add_argument("--web-port", type=int, default=8765, help="Web UI port. Use 0 to auto-select.")
    parser.add_argument("--worker-port", type=int, default=0, help="Loopback secure worker port. Use 0 to auto-select.")
    parser.add_argument("--output-root", default="runs/local_user_flow", help="Output directory for public goal state.")
    parser.add_argument("--web-token", default=None, help="Optional Web API token for local shared machines.")
    parser.add_argument("--self-check", action="store_true", help="Run the full goal/proposal/approval/report flow and exit.")
    args = parser.parse_args()

    if not (0 <= args.web_port <= 65535 and 0 <= args.worker_port <= 65535):
        print("local_user_flow=failed")
        print("error=invalid_port")
        return 2

    servers = LocalUserFlowServers(
        host=args.host,
        web_port=args.web_port,
        worker_port=args.worker_port,
        output_root=Path(args.output_root),
        web_token=args.web_token,
    )

    try:
        servers.start()
        worker_ready = _wait_for_health(f"{servers.worker_url}/api/health", timeout_seconds=5.0)
        web_ready = _wait_for_health(f"{servers.web_url}/api/health", token=args.web_token, timeout_seconds=5.0)
        if not worker_ready or not web_ready:
            print("local_user_flow=failed")
            print("error=startup_health_check_failed")
            return 3

        print("local_user_flow=started")
        print(f"web_url={servers.web_url}")
        if servers.web_port_fallback:
            print("web_port_fallback=auto")
        print(f"worker_url={servers.worker_url}")
        print("dataset=retinamnist-public")
        print("next_steps=Run Example Flow -> Review public report -> Download Evidence Summary")

        if args.self_check:
            result = _run_goal_self_check(servers.web_url, web_token=args.web_token, worker_token=servers.worker_token)
            if result == 0:
                print("local_user_flow_check=ok")
            return result

        print("Press Ctrl+C to stop.")
        while True:
            time.sleep(3600)
    except KeyboardInterrupt:
        print("\nStopping local PI Agent user flow.")
        return 0
    except OSError as exc:
        print("local_user_flow=failed")
        print(f"error={exc.__class__.__name__}")
        return 3
    finally:
        servers.stop()


if __name__ == "__main__":
    raise SystemExit(main())
