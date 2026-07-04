from __future__ import annotations

import http.client
import json
import os
import re
import threading
import unittest
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from pi_agent.goals.store import GoalStore
from pi_agent.llm.base import LLMRequest
from pi_agent.web.server import make_handler, validate_web_bind_security
from pi_agent.worker.server import make_worker_handler


class FakeWorkerHandler(BaseHTTPRequestHandler):
    last_headers: dict[str, str] = {}
    last_body: dict[str, Any] = {}
    default_health_payload: dict[str, Any] = {
        "status": "ok",
        "worker_version": "PIAgentSecureWorker/0.1",
        "auth_required": True,
        "allowed_clients_configured": True,
        "command_count": 12,
        "commands": [
            "analyze_data",
            "check_split_leakage",
            "analyze_metrics",
            "analyze_errors",
            "analyze_class_balance",
            "analyze_subgroup_metrics",
            "draft_model_card",
            "propose_hypothesis",
            "review_plan",
            "evolve_plan",
            "run_approved_step",
            "finalize_report",
        ],
        "registry": {
            "dataset_manifest_count": 2,
            "metrics_file_count": 1,
            "public_artifact_count": 1,
        },
        "llm": {
            "backend": "llama_cpp",
            "status": "configured",
            "base_url_kind": "loopback",
            "model_configured": True,
        },
        "gpu": {
            "status": "configured",
            "summary": "GPU runtime environment variables are present",
        },
    }
    health_payload: dict[str, Any] = dict(default_health_payload)
    payload: dict[str, Any] = {
        "status": "ok",
        "command": "analyze_data",
        "public_output_type": "DataAnalysisCard",
        "public_card": {
            "card_id": "data-inventory",
            "title": "Dataset inventory",
            "analysis_type": "inventory",
            "status": "ok",
            "summary": "Synthetic manifest summarized without row-level records.",
            "metrics": {"n_rows": 20},
            "tables": [],
            "caveats": [],
            "suppression_applied": False,
        },
    }

    def log_message(self, fmt: str, *args: Any) -> None:
        return

    def do_GET(self) -> None:
        if self.path != "/api/health":
            self.send_response(HTTPStatus.NOT_FOUND)
            self.end_headers()
            return
        data = json.dumps(type(self).health_payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    # When set, the worker rejects POSTs with this HTTP status (simulates a PC2
    # auth/transport failure such as 401/403/502).
    force_post_status: int | None = None

    def do_POST(self) -> None:
        type(self).last_headers = {key: value for key, value in self.headers.items()}
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length).decode("utf-8")
        type(self).last_body = json.loads(raw) if raw else {}
        if type(self).force_post_status is not None:
            data = json.dumps({"error": "unauthorized"}).encode("utf-8")
            self.send_response(type(self).force_post_status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        data = json.dumps(type(self).payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class CapturingLLMBackend:
    name = "capture"

    def __init__(self, response: str) -> None:
        self.response = response
        self.requests: list[LLMRequest] = []

    def generate(self, request: LLMRequest) -> str:
        self.requests.append(request)
        return self.response


def _step_result_payload(public_card: dict[str, Any], *, step_id: str = "step-abc123def456") -> dict[str, Any]:
    return {
        "step_id": step_id,
        "worker_status": "ok",
        "command": "analyze_data",
        "public_output_type": "DataAnalysisCard",
        "public_card": public_card,
    }


class WebGoalFlowTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = TemporaryDirectory()
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(self.temp_dir.name))
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.host, self.port = self.server.server_address

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)
        self.temp_dir.cleanup()

    def _request(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> tuple[int, dict[str, Any]]:
        request_headers = {"Content-Type": "application/json"}
        request_headers.update(headers or {})
        raw_body = json.dumps(body).encode("utf-8") if body is not None else None
        conn = http.client.HTTPConnection(self.host, self.port, timeout=10)
        try:
            conn.request(method, path, body=raw_body, headers=request_headers)
            response = conn.getresponse()
            payload = json.loads(response.read().decode("utf-8"))
            return response.status, payload
        finally:
            conn.close()

    def _request_text(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> tuple[int, str]:
        request_headers = {"Content-Type": "application/json"}
        request_headers.update(headers or {})
        raw_body = json.dumps(body).encode("utf-8") if body is not None else None
        conn = http.client.HTTPConnection(self.host, self.port, timeout=10)
        try:
            conn.request(method, path, body=raw_body, headers=request_headers)
            response = conn.getresponse()
            return response.status, response.read().decode("utf-8")
        finally:
            conn.close()

    def test_worker_auth_failure_blocks_goal_without_crashing(self) -> None:
        # Regression: a PC2 401/403 maps to an unregistered worker code; blocking
        # the goal must not raise an unknown-event-type error out of the except
        # block (which would drop the connection and desync the goal).
        worker, worker_thread, worker_url = self._start_fake_worker()
        old_url = os.environ.get("PI_WORKER_URL")
        old_tok = os.environ.get("PI_AGENT_WORKER_TOKEN")
        os.environ["PI_WORKER_URL"] = worker_url
        os.environ["PI_AGENT_WORKER_TOKEN"] = "worker-token"
        try:
            goal = self._create_goal()
            proposal = self._propose_step(goal["goal_id"])
            self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/approve-proposal",
                {"step_id": proposal["step_id"], "proposal_hash": proposal["proposal_hash"]},
            )
            FakeWorkerHandler.force_post_status = 401
            status, payload = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/run-approved-step",
                {"step_id": proposal["step_id"], "proposal_hash": proposal["proposal_hash"]},
            )
            # A clean error response is returned (not a dropped connection) and the
            # goal is consistently blocked.
            self.assertEqual(502, status)
            self.assertEqual("worker_unauthorized", payload["error"])
            self.assertEqual("blocked", payload["goal"]["status"])
        finally:
            FakeWorkerHandler.force_post_status = None
            worker.shutdown()
            worker.server_close()
            worker_thread.join(timeout=5)
            if old_url is None:
                os.environ.pop("PI_WORKER_URL", None)
            else:
                os.environ["PI_WORKER_URL"] = old_url
            if old_tok is None:
                os.environ.pop("PI_AGENT_WORKER_TOKEN", None)
            else:
                os.environ["PI_AGENT_WORKER_TOKEN"] = old_tok

    def test_empty_body_with_form_content_type_is_rejected_csrf(self) -> None:
        # MED-1: a zero/whitespace body with a non-JSON content type (a browser
        # form simple-request) must be rejected before the empty-body shortcut.
        conn = http.client.HTTPConnection(self.host, self.port, timeout=10)
        try:
            conn.request("POST", "/api/goals", body=b"", headers={"Content-Type": "text/plain"})
            response = conn.getresponse()
            response.read()
            self.assertEqual(400, response.status)
        finally:
            conn.close()

    def test_non_json_content_type_is_rejected_csrf(self) -> None:
        # A browser cross-site form can only send text/plain as a simple request;
        # the JSON API must reject it so form-based CSRF cannot forge a goal.
        status, _ = self._request(
            "POST",
            "/api/goals",
            {"title": "x", "objective": "y"},
            headers={"Content-Type": "text/plain"},
        )
        self.assertEqual(400, status)

    def test_security_headers_present(self) -> None:
        conn = http.client.HTTPConnection(self.host, self.port, timeout=10)
        try:
            conn.request("GET", "/api/health")
            response = conn.getresponse()
            response.read()
            self.assertIn("default-src 'self'", response.getheader("Content-Security-Policy") or "")
            self.assertEqual("DENY", response.getheader("X-Frame-Options"))
            self.assertEqual("nosniff", response.getheader("X-Content-Type-Options"))
        finally:
            conn.close()

    def _create_goal(self) -> dict[str, Any]:
        status, payload = self._request(
            "POST",
            "/api/goals",
            {"title": "Fundus secure co-scientist demo", "objective": "Run one reviewed safe step."},
        )
        self.assertEqual(201, status)
        return payload["goal"]

    def _propose_step(self, goal_id: str) -> dict[str, Any]:
        status, payload = self._request(
            "POST",
            f"/api/goals/{goal_id}/messages",
            {
                "message": "Please propose one safe aggregate data-analysis step.",
                "command": "analyze_data",
                "command_args": {"manifest_id": "synthetic-demo"},
                "evidence_refs": ["data-inventory"],
            },
        )
        self.assertEqual(200, status)
        return payload["proposal"]

    def _start_fake_worker(self) -> tuple[ThreadingHTTPServer, threading.Thread, str]:
        FakeWorkerHandler.last_headers = {}
        FakeWorkerHandler.last_body = {}
        FakeWorkerHandler.health_payload = json.loads(json.dumps(FakeWorkerHandler.default_health_payload))
        server = ThreadingHTTPServer(("127.0.0.1", 0), FakeWorkerHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        host, port = server.server_address
        return server, thread, f"http://{host}:{port}"

    def _frontend_source(self, *relative_paths: str) -> str:
        root = Path(__file__).resolve().parents[1]
        return "\n".join((root / path).read_text(encoding="utf-8") for path in relative_paths)

    def test_post_goals_creates_goal_and_public_event(self) -> None:
        goal = self._create_goal()

        self.assertTrue(goal["goal_id"].startswith("goal-"))
        self.assertEqual("created", goal["phase"])
        self.assertNotIn("last_private_seq", goal)

        status, events_payload = self._request("GET", f"/api/goals/{goal['goal_id']}/events?cursor=0")
        self.assertEqual(200, status)
        self.assertEqual(goal["goal_id"], events_payload["goal"]["goal_id"])
        self.assertNotIn("last_private_seq", events_payload["goal"])
        self.assertEqual(["goal_created"], [event["event_type"] for event in events_payload["events"]])

    def test_get_goals_lists_recent_public_goal_states(self) -> None:
        first = self._create_goal()
        second_status, second_payload = self._request(
            "POST",
            "/api/goals",
            {"title": "Second session", "objective": "Resume from a recent session."},
        )
        self.assertEqual(201, second_status)
        second = second_payload["goal"]

        status, payload = self._request("GET", "/api/goals?limit=10")
        self.assertEqual(200, status)
        goal_ids = [goal["goal_id"] for goal in payload["goals"]]

        self.assertIn(first["goal_id"], goal_ids)
        self.assertIn(second["goal_id"], goal_ids)
        self.assertNotIn("last_private_seq", payload["goals"][0])
        self.assertIn("updated_at_unix", payload["goals"][0])

        limited_status, limited_payload = self._request("GET", "/api/goals?limit=1")
        self.assertEqual(200, limited_status)
        self.assertEqual(1, len(limited_payload["goals"]))

        bad_status, bad_payload = self._request("GET", "/api/goals?limit=0")
        self.assertEqual(400, bad_status)
        self.assertEqual("bad_request", bad_payload["error"])

    def test_goal_state_keeps_private_sequence_out_of_public_payload(self) -> None:
        store = GoalStore(Path(self.temp_dir.name) / "state-check")
        goal = store.create_goal(title="Public state check", objective="Do not expose private sequence.")
        goal = store.update_goal(goal.goal_id, last_private_seq=7, last_public_seq=3)

        public = goal.to_public_dict()
        stored = json.loads((Path(self.temp_dir.name) / "state-check" / goal.goal_id / "goal.json").read_text())

        self.assertNotIn("last_private_seq", public)
        self.assertEqual(3, public["last_public_seq"])
        self.assertEqual(7, stored["last_private_seq"])

    def test_usage_doc_goal_api_payloads_work_with_token_mode(self) -> None:
        old_token = os.environ.get("PI_AGENT_WEB_TOKEN")
        os.environ["PI_AGENT_WEB_TOKEN"] = "usage-doc-token"
        auth = {"Authorization": "Bearer usage-doc-token"}
        try:
            status, payload = self._request(
                "POST",
                "/api/goals",
                {
                    "title": "synthetic fundus demo",
                    "objective": "Run one reviewed safe aggregate data-analysis step.",
                },
                headers=auth,
            )
            self.assertEqual(201, status)
            goal_id = payload["goal"]["goal_id"]

            status, payload = self._request(
                "POST",
                f"/api/goals/{goal_id}/messages",
                {
                    "message": "Please propose one safe aggregate data-analysis step.",
                    "command": "analyze_data",
                    "command_args": {"manifest_id": "synthetic-demo"},
                    "evidence_refs": ["operator-question"],
                },
                headers=auth,
            )
            self.assertEqual(200, status)
            self.assertEqual("analyze_data", payload["proposal"]["command"])
        finally:
            if old_token is None:
                os.environ.pop("PI_AGENT_WEB_TOKEN", None)
            else:
                os.environ["PI_AGENT_WEB_TOKEN"] = old_token

    def test_frontend_contract_identifies_goal_event_api_as_stable_surface(self) -> None:
        status, payload = self._request("GET", "/api/frontend-contract")

        self.assertEqual(200, status)
        self.assertEqual("pi_agent_frontend_contract.v1", payload["contract"])
        self.assertIn("GET /api/goals?limit={n}", payload["stable_frontend_api_paths"])
        self.assertIn("GET /api/worker/check", payload["stable_frontend_api_paths"])
        self.assertIn("POST /api/goals", payload["stable_frontend_api_paths"])
        self.assertIn("GET /api/goals/{goal_id}/events?cursor={seq}", payload["stable_frontend_api_paths"])
        self.assertIn("POST /api/goals/{goal_id}/approve-proposal", payload["stable_frontend_api_paths"])
        self.assertNotIn("POST /api/run", payload["stable_frontend_api_paths"])
        self.assertIn("POST /api/run", payload["compatibility_api_paths"])
        self.assertIn("human_approval_required", payload["frontend_event_types"])
        self.assertIn("step_result_card", payload["frontend_event_types"])
        self.assertIn("final_report_ready", payload["frontend_event_types"])
        self.assertEqual("pi_agent_goal_events.v1", payload["event_contract"]["version"])
        event_specs = {event["event_type"]: event for event in payload["event_contract"]["events"]}
        self.assertEqual(set(payload["frontend_event_types"]), set(event_specs))
        self.assertEqual(["title", "objective"], event_specs["goal_created"]["required_payload_keys"])
        self.assertIn("proposal_hash", event_specs["human_approval_required"]["required_payload_keys"])
        self.assertIn("public_report", event_specs["final_report_ready"]["required_payload_keys"])
        serialized = json.dumps(payload, ensure_ascii=False).lower()
        self.assertNotIn("addon", serialized)
        self.assertNotIn(str(Path(self.temp_dir.name)).lower(), serialized)

    def test_health_reports_worker_readiness_without_raw_worker_config(self) -> None:
        old_worker_url = os.environ.get("PI_WORKER_URL")
        old_worker_token = os.environ.get("PI_AGENT_WORKER_TOKEN")
        os.environ["PI_WORKER_URL"] = "http://100.64.0.10:9000"
        os.environ["PI_AGENT_WORKER_TOKEN"] = "worker-token"
        try:
            status, payload = self._request("GET", "/api/health")
        finally:
            if old_worker_url is None:
                os.environ.pop("PI_WORKER_URL", None)
            else:
                os.environ["PI_WORKER_URL"] = old_worker_url
            if old_worker_token is None:
                os.environ.pop("PI_AGENT_WORKER_TOKEN", None)
            else:
                os.environ["PI_AGENT_WORKER_TOKEN"] = old_worker_token

        self.assertEqual(200, status)
        self.assertEqual("ok", payload["status"])
        self.assertTrue(payload["worker_configured"])
        self.assertTrue(payload["worker_url_configured"])
        self.assertTrue(payload["worker_auth_configured"])
        self.assertEqual("private_overlay_ipv4", payload["worker_endpoint_kind"])
        self.assertEqual("remote_worker", payload["run_mode"])
        serialized = json.dumps(payload, ensure_ascii=False)
        self.assertNotIn("100.64.0.10", serialized)
        self.assertNotIn("worker-token", serialized)

    def test_worker_check_proxies_public_health_without_raw_endpoint(self) -> None:
        worker, worker_thread, worker_url = self._start_fake_worker()
        old_worker_url = os.environ.get("PI_WORKER_URL")
        old_worker_token = os.environ.get("PI_AGENT_WORKER_TOKEN")
        os.environ["PI_WORKER_URL"] = worker_url
        os.environ["PI_AGENT_WORKER_TOKEN"] = "worker-token"
        try:
            status, payload = self._request("GET", "/api/worker/check")

            self.assertEqual(200, status)
            self.assertEqual("ok", payload["status"])
            self.assertTrue(payload["worker"]["reachable"])
            self.assertEqual("loopback", payload["worker"]["endpoint_kind"])
            self.assertEqual(12, payload["worker"]["command_count"])
            self.assertEqual(12, payload["worker"]["expected_command_count"])
            self.assertEqual("compatible", payload["worker"]["registry_status"])
            self.assertEqual([], payload["worker"]["missing_commands"])
            self.assertEqual([], payload["worker"]["extra_commands"])
            self.assertIn("analyze_subgroup_metrics", payload["worker"]["commands"])
            self.assertEqual(2, payload["worker"]["registry"]["dataset_manifest_count"])
            self.assertEqual("configured", payload["worker"]["llm"]["status"])
            self.assertEqual("configured", payload["worker"]["gpu"]["status"])
            self.assertNotIn(worker_url, str(payload))
            self.assertNotIn("worker-token", str(payload))
        finally:
            worker.shutdown()
            worker.server_close()
            worker_thread.join(timeout=5)
            if old_worker_url is None:
                os.environ.pop("PI_WORKER_URL", None)
            else:
                os.environ["PI_WORKER_URL"] = old_worker_url
            if old_worker_token is None:
                os.environ.pop("PI_AGENT_WORKER_TOKEN", None)
            else:
                os.environ["PI_AGENT_WORKER_TOKEN"] = old_worker_token

    def test_worker_check_reports_command_registry_mismatch(self) -> None:
        FakeWorkerHandler.health_payload = {
            **json.loads(json.dumps(FakeWorkerHandler.default_health_payload)),
            "command_count": 11,
            "commands": [
                "analyze_data",
                "check_split_leakage",
                "analyze_metrics",
                "analyze_errors",
                "analyze_class_balance",
                "draft_model_card",
                "propose_hypothesis",
                "review_plan",
                "evolve_plan",
                "run_approved_step",
                "finalize_report",
            ],
        }
        worker, worker_thread, worker_url = self._start_fake_worker()
        FakeWorkerHandler.health_payload = {
            **json.loads(json.dumps(FakeWorkerHandler.default_health_payload)),
            "command_count": 11,
            "commands": [
                "analyze_data",
                "check_split_leakage",
                "analyze_metrics",
                "analyze_errors",
                "analyze_class_balance",
                "draft_model_card",
                "propose_hypothesis",
                "review_plan",
                "evolve_plan",
                "run_approved_step",
                "finalize_report",
            ],
        }
        old_worker_url = os.environ.get("PI_WORKER_URL")
        old_worker_token = os.environ.get("PI_AGENT_WORKER_TOKEN")
        os.environ["PI_WORKER_URL"] = worker_url
        os.environ["PI_AGENT_WORKER_TOKEN"] = "worker-token"
        try:
            status, payload = self._request("GET", "/api/worker/check")

            self.assertEqual(200, status)
            self.assertEqual("mismatch", payload["worker"]["registry_status"])
            self.assertEqual(12, payload["worker"]["expected_command_count"])
            self.assertEqual(["analyze_subgroup_metrics"], payload["worker"]["missing_commands"])
            self.assertEqual([], payload["worker"]["extra_commands"])
        finally:
            worker.shutdown()
            worker.server_close()
            worker_thread.join(timeout=5)
            if old_worker_url is None:
                os.environ.pop("PI_WORKER_URL", None)
            else:
                os.environ["PI_WORKER_URL"] = old_worker_url
            if old_worker_token is None:
                os.environ.pop("PI_AGENT_WORKER_TOKEN", None)
            else:
                os.environ["PI_AGENT_WORKER_TOKEN"] = old_worker_token

    def test_non_loopback_web_bind_requires_web_token(self) -> None:
        old_token = os.environ.get("PI_AGENT_WEB_TOKEN")
        os.environ.pop("PI_AGENT_WEB_TOKEN", None)
        try:
            with self.assertRaisesRegex(ValueError, "web_token_required_for_non_loopback_bind"):
                validate_web_bind_security("0.0.0.0")
            with self.assertRaisesRegex(ValueError, "web_token_required_for_non_loopback_bind"):
                validate_web_bind_security("192.168.1.10")
            validate_web_bind_security("127.0.0.1")

            os.environ["PI_AGENT_WEB_TOKEN"] = "web-session-token"
            validate_web_bind_security("0.0.0.0")
            validate_web_bind_security("192.168.1.10")
        finally:
            if old_token is None:
                os.environ.pop("PI_AGENT_WEB_TOKEN", None)
            else:
                os.environ["PI_AGENT_WEB_TOKEN"] = old_token

    def test_goal_creation_rejects_url_or_token_like_public_text(self) -> None:
        status, payload = self._request(
            "POST",
            "/api/goals",
            {
                "title": "Unsafe worker URL",
                "objective": "Use http://192.168.56.20:9000 with Authorization: Bearer secret-token",
            },
        )

        self.assertEqual(400, status)
        self.assertEqual("bad_request", payload["error"])
        goals_root = Path(self.temp_dir.name) / "goals"
        self.assertEqual([], list(goals_root.glob("goal-*")))

    def test_goal_ui_exposes_run_approved_step_control(self) -> None:
        root = Path(__file__).resolve().parents[1]
        html = (root / "src" / "pi_agent" / "web" / "static" / "index.html").read_text(encoding="utf-8")
        app = (root / "frontend" / "src" / "App.jsx").read_text(encoding="utf-8")
        ui_source = self._frontend_source(
            "frontend/src/App.jsx",
            "frontend/src/components/ApprovalQueue.jsx",
            "frontend/src/components/ChatConsole.jsx",
            "frontend/src/components/GuidedFlow.jsx",
            "frontend/src/components/ReportPanel.jsx",
            "frontend/src/components/StatusPanels.jsx",
            "frontend/src/lib/eventModel.js",
        )
        static_assets = list((root / "src" / "pi_agent" / "web" / "static" / "assets").glob("index-*.js"))

        self.assertIn('id="root"', html)
        self.assertTrue(static_assets)
        self.assertIn("Secure PI Co-Scientist", ui_source)
        self.assertIn("Research Console", ui_source)
        self.assertIn("Agent Event Stream", ui_source)
        self.assertIn("Research Flow", ui_source)
        self.assertIn("Next Step", ui_source)
        self.assertIn("Review & Approve", ui_source)
        self.assertIn("Final Report", ui_source)
        self.assertIn("Capability Status", ui_source)
        self.assertIn("Start Goal", ui_source)
        self.assertIn("Continue", ui_source)
        self.assertIn("Developer Tests", ui_source)
        self.assertIn("developerMode", ui_source)
        self.assertIn("New Session", ui_source)
        self.assertIn("Run Example Flow", ui_source)
        self.assertIn("Reset", ui_source)
        self.assertIn("Download Evidence Summary", ui_source)
        self.assertIn("Run Progress", ui_source)
        self.assertIn("Check Worker", ui_source)
        self.assertIn("Print / PDF", ui_source)
        self.assertIn("Markdown", ui_source)
        self.assertIn("HTML", ui_source)
        self.assertIn("JSON", ui_source)
        self.assertIn("Public Metric Summary", ui_source)
        self.assertIn("Public report summary", ui_source)
        self.assertIn("reportMetricRows", ui_source)
        self.assertIn("reportOverview", ui_source)
        self.assertIn("buildReportMarkdown", ui_source)
        self.assertIn("buildReportHtml", ui_source)
        self.assertIn("operationStatusLine", ui_source)
        self.assertIn("active operation", ui_source)
        self.assertIn("readinessSummary", ui_source)
        self.assertIn("Worker readiness score", ui_source)
        self.assertIn("chatLineForEvent", ui_source)
        self.assertIn("liveAgentLine", ui_source)
        self.assertIn("public event #", ui_source)
        self.assertIn("좋습니다. 이 연구 질문을 goal로", ui_source)
        e2e_source = (root / "frontend" / "e2e" / "pi-console-smoke.mjs").read_text(encoding="utf-8")
        capture_source = (root / "frontend" / "e2e" / "pi-console-doc-captures.mjs").read_text(encoding="utf-8")
        frontend_package = json.loads((root / "frontend" / "package.json").read_text(encoding="utf-8"))
        self.assertIn('log("chat_transcript", "conversational")', e2e_source)
        self.assertIn('log("split_leakage_step", "visible")', e2e_source)
        self.assertIn("PI_AGENT_UI_ALLOW_LLM_WAITING", e2e_source)
        self.assertIn('log("llm_waiting", "visible")', e2e_source)
        self.assertIn('log("developer_controls_default_hidden", "ok")', e2e_source)
        self.assertIn('log("developer_mode", "visible")', e2e_source)
        self.assertEqual("node e2e/pi-console-doc-captures.mjs", frontend_package["scripts"]["capture:docs"])
        self.assertIn('data-testid="operator-grid"', app)
        self.assertIn('data-testid="developer-mode-panel"', app)
        self.assertIn('data-testid="operator-readiness-panel"', app)
        self.assertIn('data-testid="final-report-panel"', app)
        self.assertIn("secure-pi-console-overview-short.png", capture_source)
        self.assertIn("secure-pi-console-mobile-short.png", capture_source)
        self.assertIn("secure-pi-pc2-readiness-short.png", capture_source)
        self.assertIn("secure-pi-final-report-short.png", capture_source)
        self.assertIn('fullPage: false', capture_source)
        self.assertNotIn('fullPage: true', capture_source)
        self.assertIn("capture_staged", capture_source)
        self.assertIn("publishCaptures", capture_source)
        self.assertIn("llm_waiting_without_final_report_capture", capture_source)
        self.assertIn("friendlyErrorMessage", ui_source)
        self.assertIn("nextOperatorAction", ui_source)
        self.assertIn("OperatorReadiness", ui_source)
        self.assertIn("approveConsoleStep", app)
        self.assertIn("runApprovedConsoleStep", app)
        self.assertIn("finalizeConsoleReport", app)
        self.assertIn("runGuidedDemo", app)
        self.assertIn('snapshot.goal?.phase === "waiting_for_llm"', app)
        self.assertIn("resetDemoSession", app)
        self.assertIn("downloadEvidenceSummary", app)
        self.assertIn("Promise.allSettled", app)
        self.assertIn("setHealth(healthResult.value)", app)
        self.assertIn("setContract(contractResult.value)", app)
        self.assertIn("isTokenRequired", app)
        self.assertIn("latestUnacknowledgedReview", ui_source)
        self.assertIn("acknowledgeLatestReviewFromQueue", app)
        self.assertIn("runApprovedStep", ui_source)
        self.assertIn("finalizeReport", ui_source)
        self.assertIn("canFinalizeGuidedReport", ui_source)
        self.assertIn("resumeGoal", app)
        self.assertIn("blockedResumePlan", ui_source)
        self.assertIn("Retry Approved Step", ui_source)
        self.assertIn("Return to Review", ui_source)
        self.assertIn("resumePlan.target_phase", app)
        self.assertIn("acknowledgeDataReview", ui_source)
        self.assertNotIn("Trace Demo", ui_source)
        self.assertNotIn("Run Trace Demo", ui_source)
        self.assertNotIn("caseSelect", ui_source)
        self.assertNotIn("runDemo", ui_source)

    def test_report_panel_summarizes_only_public_report_fields(self) -> None:
        ui_source = self._frontend_source("frontend/src/components/ReportPanel.jsx", "frontend/src/lib/eventModel.js")

        self.assertIn("const SENSITIVE_REPORT_KEY_PATTERN", ui_source)
        self.assertIn("reportSections(events)", ui_source)
        self.assertIn("reportMetricRows(events)", ui_source)
        self.assertIn("formatMetricValue(row.value)", ui_source)
        self.assertIn("validator-approved report fields only", ui_source)
        self.assertNotIn("manifest_path", ui_source)
        self.assertNotIn("metrics_path", ui_source)

    def test_goal_ui_allows_command_specific_args_for_data_analysis_addons(self) -> None:
        event_model = self._frontend_source("frontend/src/lib/eventModel.js")
        ui_source = self._frontend_source("frontend/src/lib/eventModel.js", "frontend/src/components/StatusPanels.jsx")

        self.assertIn("export const guidedSteps = [", event_model)
        self.assertIn('command: "analyze_data"', event_model)
        self.assertIn('command_args: { manifest_id: "retinamnist-public" }', event_model)
        self.assertIn('evidence_refs: ["operator-question"]', event_model)
        self.assertIn('command: "analyze_class_balance"', event_model)
        self.assertIn('command_args: { manifest_id: "retinamnist-public" }', event_model)
        self.assertIn('evidence_refs: ["dataset-preflight"]', event_model)
        self.assertIn('command: "check_split_leakage"', event_model)
        self.assertIn("Split leakage detail", event_model)
        self.assertIn('message: "Check released split-leakage details before metric interpretation."', event_model)
        self.assertIn('command: "analyze_metrics"', event_model)
        self.assertIn('command_args: { metrics_id: "baseline-metrics" }', event_model)
        self.assertIn('command: "analyze_errors"', event_model)
        self.assertIn('command_args: { false_positive_count: 8, false_negative_count: 6 }', event_model)
        self.assertIn('command: "analyze_subgroup_metrics"', event_model)
        self.assertIn('command_args: { metrics_id: "baseline-metrics" }', event_model)
        self.assertIn('command: "draft_model_card"', event_model)
        self.assertIn('command_args: { manifest_id: "retinamnist-public", metrics_id: "baseline-metrics" }', event_model)
        self.assertIn('"split-leakage"', event_model)
        self.assertIn('command: "propose_hypothesis"', event_model)
        self.assertIn("Local LLM proposal", ui_source)
        self.assertIn("raw model text not released", ui_source)
        self.assertNotIn('evidence_refs: ["data-inventory"]', event_model)

    def test_demo_mode_exports_public_evidence_summary_only(self) -> None:
        event_model = self._frontend_source("frontend/src/lib/eventModel.js")
        app = self._frontend_source("frontend/src/App.jsx")

        self.assertIn("export function buildEvidenceSummary", event_model)
        self.assertIn("public_events: events.map", event_model)
        self.assertIn("summary: summarizeEvent(event)", event_model)
        self.assertIn("title: titleForEvent(event)", event_model)
        self.assertIn("downloadEvidenceSummary", app)
        self.assertIn("buildEvidenceSummary({ health, goal, events })", app)
        self.assertNotIn("raw_model_text", event_model)
        self.assertNotIn("manifest_path", event_model)
        self.assertNotIn("metrics_path", event_model)

    def test_goal_ui_uses_session_storage_for_web_token(self) -> None:
        root = Path(__file__).resolve().parents[1]
        api_source = (root / "frontend" / "src" / "api.js").read_text(encoding="utf-8")

        self.assertIn('window.sessionStorage.setItem(TOKEN_KEY', api_source)
        self.assertIn('window.sessionStorage.getItem(TOKEN_KEY', api_source)
        self.assertIn('window.sessionStorage.removeItem(TOKEN_KEY', api_source)
        self.assertNotIn("window.localStorage", api_source)

    def test_goal_ui_uses_incremental_event_cursor_for_continuous_updates(self) -> None:
        root = Path(__file__).resolve().parents[1]
        app = (root / "frontend" / "src" / "App.jsx").read_text(encoding="utf-8")
        api_source = (root / "frontend" / "src" / "api.js").read_text(encoding="utf-8")
        ui_source = self._frontend_source(
            "frontend/src/App.jsx",
            "frontend/src/components/AgentEvent.jsx",
            "frontend/src/components/StatusPanels.jsx",
            "frontend/src/lib/eventModel.js",
        )

        self.assertIn("const [cursor, setCursor] = useState(0)", app)
        self.assertIn("const [events, setEvents] = useState([])", app)
        self.assertIn("const [recentGoals, setRecentGoals] = useState([])", app)
        self.assertIn("function RecentGoalsPanel", ui_source)
        self.assertIn("loadGoalSession", app)
        self.assertIn("appendUniqueEvents", ui_source)
        self.assertIn("setCursor(Math.max", app)
        self.assertIn("listGoals", api_source)
        self.assertIn("goals?limit=${limit}", api_source)
        self.assertIn("events?cursor=${cursor}", api_source)
        self.assertIn("event?.public_payload || event?.payload || {}", ui_source)
        self.assertIn("<TimelineStrip events={events} />", app)

    def test_web_server_serves_vite_static_assets(self) -> None:
        status, html = self._request_text("GET", "/")
        self.assertEqual(200, status)
        self.assertIn('id="root"', html)
        asset_match = re.search(r'src="(/static/assets/index-[^"]+\.js)"', html)
        self.assertIsNotNone(asset_match)

        asset_status, asset_text = self._request_text("GET", asset_match.group(1))
        self.assertEqual(200, asset_status)
        self.assertIn("Secure PI Co-Scientist", asset_text)

        traversal_status, traversal_payload = self._request("GET", "/static/../server.py")
        self.assertEqual(404, traversal_status)
        self.assertEqual("static_file_not_found", traversal_payload["error"])

    def test_goal_message_creates_step_proposal_and_human_approval_event(self) -> None:
        goal = self._create_goal()
        proposal = self._propose_step(goal["goal_id"])

        self.assertEqual("analyze_data", proposal["command"])
        self.assertTrue(proposal["proposal_hash"])

        status, events_payload = self._request("GET", f"/api/goals/{goal['goal_id']}/events?cursor=0")
        self.assertEqual(200, status)
        self.assertEqual(
            ["goal_created", "step_proposed", "human_approval_required"],
            [event["event_type"] for event in events_payload["events"]],
        )

    def test_goal_events_cursor_streams_only_new_updates_across_step_lifecycle(self) -> None:
        worker, worker_thread, worker_url = self._start_fake_worker()
        old_worker_url = os.environ.get("PI_WORKER_URL")
        old_worker_token = os.environ.get("PI_AGENT_WORKER_TOKEN")
        os.environ["PI_WORKER_URL"] = worker_url
        os.environ["PI_AGENT_WORKER_TOKEN"] = "worker-token"
        try:
            goal = self._create_goal()

            def read_new(cursor: int) -> list[dict[str, Any]]:
                status, payload = self._request("GET", f"/api/goals/{goal['goal_id']}/events?cursor={cursor}")
                self.assertEqual(200, status)
                return payload["events"]

            created_events = read_new(0)
            self.assertEqual(["goal_created"], [event["event_type"] for event in created_events])
            cursor = created_events[-1]["seq"]

            proposal = self._propose_step(goal["goal_id"])
            proposed_events = read_new(cursor)
            self.assertEqual(
                ["step_proposed", "human_approval_required"],
                [event["event_type"] for event in proposed_events],
            )
            self.assertEqual([], read_new(proposed_events[-1]["seq"]))
            cursor = proposed_events[-1]["seq"]

            approve_status, _ = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/approve-proposal",
                {"step_id": proposal["step_id"], "proposal_hash": proposal["proposal_hash"]},
            )
            self.assertEqual(200, approve_status)
            approval_events = read_new(cursor)
            self.assertEqual(["proposal_approved"], [event["event_type"] for event in approval_events])
            cursor = approval_events[-1]["seq"]

            run_status, _ = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/run-approved-step",
                {"step_id": proposal["step_id"], "proposal_hash": proposal["proposal_hash"]},
            )
            self.assertEqual(200, run_status)
            run_events = read_new(cursor)
            self.assertEqual(["step_started", "step_result_card"], [event["event_type"] for event in run_events])
            self.assertEqual([], read_new(run_events[-1]["seq"]))

            all_seen = created_events + proposed_events + approval_events + run_events
            self.assertEqual([1, 2, 3, 4, 5, 6], [event["seq"] for event in all_seen])
            self.assertEqual(len({event["event_id"] for event in all_seen}), len(all_seen))
            self.assertNotIn("/data/", str(all_seen))
            self.assertNotIn("worker-token", str(all_seen))
        finally:
            worker.shutdown()
            worker.server_close()
            worker_thread.join(timeout=5)
            if old_worker_url is None:
                os.environ.pop("PI_WORKER_URL", None)
            else:
                os.environ["PI_WORKER_URL"] = old_worker_url
            if old_worker_token is None:
                os.environ.pop("PI_AGENT_WORKER_TOKEN", None)
            else:
                os.environ["PI_AGENT_WORKER_TOKEN"] = old_worker_token

    def test_plain_question_defaults_to_first_data_analysis_proposal(self) -> None:
        goal = self._create_goal()

        status, payload = self._request(
            "POST",
            f"/api/goals/{goal['goal_id']}/messages",
            {"message": "What should we check first?"},
        )

        self.assertEqual(200, status)
        proposal = payload["proposal"]
        self.assertEqual("analyze_data", proposal["command"])
        self.assertEqual({"manifest_id": "synthetic-demo"}, proposal["command_args"])
        self.assertEqual(["operator-question"], proposal["evidence_refs"])

        _, events_payload = self._request("GET", f"/api/goals/{goal['goal_id']}/events?cursor=0")
        self.assertEqual(
            ["goal_created", "step_proposed", "human_approval_required"],
            [event["event_type"] for event in events_payload["events"]],
        )

    def test_goal_message_requires_data_preflight_before_llm_step(self) -> None:
        goal = self._create_goal()

        status, payload = self._request(
            "POST",
            f"/api/goals/{goal['goal_id']}/messages",
            {
                "message": "Generate a hypothesis before checking data.",
                "command": "propose_hypothesis",
                "command_args": {"goal": "improve aggregate fundus model"},
                "evidence_refs": ["manual-note"],
            },
        )

        self.assertEqual(409, status)
        self.assertEqual("data_preflight_required", payload["error"])

        events_status, events_payload = self._request("GET", f"/api/goals/{goal['goal_id']}/events?cursor=0")
        self.assertEqual(200, events_status)
        self.assertEqual(["goal_created"], [event["event_type"] for event in events_payload["events"]])

    def test_goal_message_rejects_unknown_command_without_state_change(self) -> None:
        goal = self._create_goal()

        status, payload = self._request(
            "POST",
            f"/api/goals/{goal['goal_id']}/messages",
            {
                "message": "Run an unregistered addon.",
                "command": "train_everything",
                "command_args": {"manifest_id": "synthetic-demo"},
                "evidence_refs": ["operator-note"],
            },
        )

        self.assertEqual(400, status)
        self.assertEqual("unknown_worker_command", payload["error"])

        events_status, events_payload = self._request("GET", f"/api/goals/{goal['goal_id']}/events?cursor=0")
        self.assertEqual(200, events_status)
        self.assertEqual(["goal_created"], [event["event_type"] for event in events_payload["events"]])

    def test_goal_message_rejects_lifecycle_command_without_state_change(self) -> None:
        goal = self._create_goal()

        status, payload = self._request(
            "POST",
            f"/api/goals/{goal['goal_id']}/messages",
            {
                "message": "Finalize directly through a generic proposal.",
                "command": "finalize_report",
                "command_args": {"title": "Unsafe report path"},
                "evidence_refs": ["operator-note"],
            },
        )

        self.assertEqual(400, status)
        self.assertEqual("command_not_proposable", payload["error"])

        events_status, events_payload = self._request("GET", f"/api/goals/{goal['goal_id']}/events?cursor=0")
        self.assertEqual(200, events_status)
        self.assertEqual(["goal_created"], [event["event_type"] for event in events_payload["events"]])

    def test_approve_proposal_rejects_wrong_hash_and_accepts_correct_once(self) -> None:
        goal = self._create_goal()
        proposal = self._propose_step(goal["goal_id"])

        wrong_status, wrong_payload = self._request(
            "POST",
            f"/api/goals/{goal['goal_id']}/approve-proposal",
            {"step_id": proposal["step_id"], "proposal_hash": "bad"},
        )
        self.assertEqual(409, wrong_status)
        self.assertEqual("proposal_hash_mismatch", wrong_payload["error"])

        ok_status, ok_payload = self._request(
            "POST",
            f"/api/goals/{goal['goal_id']}/approve-proposal",
            {"step_id": proposal["step_id"], "proposal_hash": proposal["proposal_hash"]},
        )
        self.assertEqual(200, ok_status)
        self.assertEqual("running", ok_payload["goal"]["phase"])

        replay_status, replay_payload = self._request(
            "POST",
            f"/api/goals/{goal['goal_id']}/approve-proposal",
            {"step_id": proposal["step_id"], "proposal_hash": proposal["proposal_hash"]},
        )
        self.assertEqual(409, replay_status)
        self.assertEqual("proposal_already_consumed", replay_payload["error"])

    def test_run_approved_step_executes_worker_and_records_public_result(self) -> None:
        worker, worker_thread, worker_url = self._start_fake_worker()
        old_worker_url = os.environ.get("PI_WORKER_URL")
        old_worker_token = os.environ.get("PI_AGENT_WORKER_TOKEN")
        os.environ["PI_WORKER_URL"] = worker_url
        os.environ["PI_AGENT_WORKER_TOKEN"] = "worker-token"
        try:
            goal = self._create_goal()
            proposal = self._propose_step(goal["goal_id"])
            ok_status, _ = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/approve-proposal",
                {"step_id": proposal["step_id"], "proposal_hash": proposal["proposal_hash"]},
            )
            self.assertEqual(200, ok_status)

            run_status, run_payload = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/run-approved-step",
                {"step_id": proposal["step_id"], "proposal_hash": proposal["proposal_hash"]},
            )

            self.assertEqual(200, run_status)
            self.assertEqual("reviewing", run_payload["goal"]["phase"])
            self.assertEqual("Bearer worker-token", FakeWorkerHandler.last_headers["Authorization"])
            self.assertEqual(
                {"command": "analyze_data", "payload": {"manifest_id": "synthetic-demo"}},
                FakeWorkerHandler.last_body,
            )

            status, events_payload = self._request("GET", f"/api/goals/{goal['goal_id']}/events?cursor=0")
            self.assertEqual(200, status)
            event_types = [event["event_type"] for event in events_payload["events"]]
            self.assertEqual(
                [
                    "goal_created",
                    "step_proposed",
                    "human_approval_required",
                    "proposal_approved",
                    "step_started",
                    "step_result_card",
                ],
                event_types,
            )
            self.assertNotIn(self.temp_dir.name, str(events_payload))
            self.assertNotIn("/data/", str(events_payload))
        finally:
            worker.shutdown()
            worker.server_close()
            worker_thread.join(timeout=5)
            if old_worker_url is None:
                os.environ.pop("PI_WORKER_URL", None)
            else:
                os.environ["PI_WORKER_URL"] = old_worker_url
            if old_worker_token is None:
                os.environ.pop("PI_AGENT_WORKER_TOKEN", None)
            else:
                os.environ["PI_AGENT_WORKER_TOKEN"] = old_worker_token

    def test_worker_result_with_unsuppressed_small_count_metric_is_protocol_error(self) -> None:
        old_payload = FakeWorkerHandler.payload
        FakeWorkerHandler.payload = {
            "status": "ok",
            "command": "analyze_data",
            "public_output_type": "DataAnalysisCard",
            "public_card": {
                "card_id": "dataset-preflight",
                "title": "Dataset preflight",
                "analysis_type": "dataset_preflight",
                "status": "ok",
                "summary": "Small synthetic cohort summarized without row-level records.",
                "metrics": {"n_rows": 2},
                "tables": [{"name": "split_counts", "rows": [{"split": "suppressed", "n": "suppressed"}]}],
                "caveats": ["Small cells are suppressed before release."],
                "suppression_applied": True,
            },
        }
        worker, worker_thread, worker_url = self._start_fake_worker()
        old_worker_url = os.environ.get("PI_WORKER_URL")
        old_worker_token = os.environ.get("PI_AGENT_WORKER_TOKEN")
        os.environ["PI_WORKER_URL"] = worker_url
        os.environ["PI_AGENT_WORKER_TOKEN"] = "worker-token"
        try:
            goal = self._create_goal()
            proposal = self._propose_step(goal["goal_id"])
            ok_status, _ = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/approve-proposal",
                {"step_id": proposal["step_id"], "proposal_hash": proposal["proposal_hash"]},
            )
            self.assertEqual(200, ok_status)

            run_status, run_payload = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/run-approved-step",
                {"step_id": proposal["step_id"], "proposal_hash": proposal["proposal_hash"]},
            )

            self.assertEqual(502, run_status)
            self.assertEqual("worker_protocol_error", run_payload["error"])
            self.assertEqual("blocked", run_payload["goal"]["phase"])

            _, events_payload = self._request("GET", f"/api/goals/{goal['goal_id']}/events?cursor=0")
            event_types = [event["event_type"] for event in events_payload["events"]]
            self.assertNotIn("step_started", event_types)
            self.assertNotIn("step_result_card", event_types)
            self.assertNotIn("n_rows", str(events_payload))
            self.assertNotIn("Small synthetic cohort", str(events_payload))
        finally:
            worker.shutdown()
            worker.server_close()
            worker_thread.join(timeout=5)
            FakeWorkerHandler.payload = old_payload
            if old_worker_url is None:
                os.environ.pop("PI_WORKER_URL", None)
            else:
                os.environ["PI_WORKER_URL"] = old_worker_url
            if old_worker_token is None:
                os.environ.pop("PI_AGENT_WORKER_TOKEN", None)
            else:
                os.environ["PI_AGENT_WORKER_TOKEN"] = old_worker_token

    def test_run_llm_step_waits_when_worker_reports_waiting_for_llm(self) -> None:
        old_payload = FakeWorkerHandler.payload
        FakeWorkerHandler.payload = {
            "status": "ok",
            "command": "analyze_data",
            "public_output_type": "DataAnalysisCard",
            "public_card": {
                "card_id": "dataset-preflight",
                "title": "Dataset preflight",
                "analysis_type": "dataset_preflight",
                "status": "ok",
                "summary": "Dataset preflight passed aggregate checks.",
                "metrics": {"n_rows": 20},
                "tables": [],
                "caveats": [],
                "suppression_applied": False,
            },
        }
        worker, worker_thread, worker_url = self._start_fake_worker()
        old_worker_url = os.environ.get("PI_WORKER_URL")
        old_worker_token = os.environ.get("PI_AGENT_WORKER_TOKEN")
        os.environ["PI_WORKER_URL"] = worker_url
        os.environ["PI_AGENT_WORKER_TOKEN"] = "worker-token"
        try:
            goal = self._create_goal()
            preflight_proposal = self._propose_step(goal["goal_id"])
            ok_status, _ = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/approve-proposal",
                {"step_id": preflight_proposal["step_id"], "proposal_hash": preflight_proposal["proposal_hash"]},
            )
            self.assertEqual(200, ok_status)
            run_status, run_payload = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/run-approved-step",
                {"step_id": preflight_proposal["step_id"], "proposal_hash": preflight_proposal["proposal_hash"]},
            )
            self.assertEqual(200, run_status)
            self.assertEqual("reviewing", run_payload["goal"]["phase"])

            propose_status, propose_payload = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/messages",
                {
                    "message": "Generate a hypothesis from the public preflight card.",
                    "command": "propose_hypothesis",
                    "command_args": {
                        "goal": "improve aggregate fundus model",
                        "evidence_bundle": {
                            "cards": [
                                {
                                    "type": "DataAnalysisCard",
                                    "card_id": "dataset-preflight",
                                    "summary": "Dataset preflight passed aggregate checks.",
                                    "metrics": {"n_rows": 20},
                                }
                            ]
                        },
                    },
                    "evidence_refs": ["dataset-preflight"],
                },
            )
            self.assertEqual(200, propose_status)
            llm_proposal = propose_payload["proposal"]

            approve_status, _ = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/approve-proposal",
                {"step_id": llm_proposal["step_id"], "proposal_hash": llm_proposal["proposal_hash"]},
            )
            self.assertEqual(200, approve_status)

            FakeWorkerHandler.payload = {
                "status": "waiting_for_llm",
                "command": "propose_hypothesis",
                "error": "llama_cpp_unavailable",
            }
            waiting_status, waiting_payload = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/run-approved-step",
                {"step_id": llm_proposal["step_id"], "proposal_hash": llm_proposal["proposal_hash"]},
            )

            self.assertEqual(200, waiting_status)
            self.assertEqual("waiting_for_llm", waiting_payload["goal"]["phase"])
            self.assertEqual("unavailable", waiting_payload["goal"]["llm_status"])
            self.assertEqual("waiting_for_llm", waiting_payload["worker_result"]["status"])
            self.assertEqual(llm_proposal["step_id"], waiting_payload["goal"]["approved_step_id"])

            _, events_payload = self._request("GET", f"/api/goals/{goal['goal_id']}/events?cursor=0")
            event_types = [event["event_type"] for event in events_payload["events"]]
            self.assertEqual(1, event_types.count("llm_unavailable"))
            self.assertEqual(1, event_types.count("step_started"))
            self.assertEqual(1, event_types.count("step_result_card"))
            self.assertNotIn("llm_public_event", event_types)
            self.assertNotIn("P12345", str(events_payload))
            self.assertNotIn("/data/", str(events_payload))

            FakeWorkerHandler.payload = {
                "status": "ok",
                "command": "propose_hypothesis",
                "public_output_type": "PublicEventEnvelope",
                "public_event": {"text": "Hypothesis: tune aggregate augmentation after LLM becomes available."},
            }
            retry_status, retry_payload = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/run-approved-step",
                {"step_id": llm_proposal["step_id"], "proposal_hash": llm_proposal["proposal_hash"]},
            )

            self.assertEqual(200, retry_status)
            self.assertEqual("reviewing", retry_payload["goal"]["phase"])
            self.assertIsNone(retry_payload["goal"]["approved_step_id"])

            _, retry_events_payload = self._request("GET", f"/api/goals/{goal['goal_id']}/events?cursor=0")
            retry_event_types = [event["event_type"] for event in retry_events_payload["events"]]
            self.assertEqual(1, retry_event_types.count("llm_unavailable"))
            self.assertEqual(2, retry_event_types.count("step_started"))
            self.assertEqual(2, retry_event_types.count("step_result_card"))
            self.assertEqual(1, retry_event_types.count("llm_public_event"))
            self.assertNotIn("P12345", str(retry_events_payload))
            self.assertNotIn("/data/", str(retry_events_payload))
        finally:
            FakeWorkerHandler.payload = old_payload
            worker.shutdown()
            worker.server_close()
            worker_thread.join(timeout=5)
            if old_worker_url is None:
                os.environ.pop("PI_WORKER_URL", None)
            else:
                os.environ["PI_WORKER_URL"] = old_worker_url
            if old_worker_token is None:
                os.environ.pop("PI_AGENT_WORKER_TOKEN", None)
            else:
                os.environ["PI_AGENT_WORKER_TOKEN"] = old_worker_token

    def test_run_llm_step_blocks_when_worker_reports_insufficient_evidence(self) -> None:
        old_payload = FakeWorkerHandler.payload
        FakeWorkerHandler.payload = {
            "status": "ok",
            "command": "analyze_data",
            "public_output_type": "DataAnalysisCard",
            "public_card": {
                "card_id": "dataset-preflight",
                "title": "Dataset preflight",
                "analysis_type": "dataset_preflight",
                "status": "ok",
                "summary": "Dataset preflight passed aggregate checks.",
                "metrics": {"n_rows": 20},
                "tables": [],
                "caveats": [],
                "suppression_applied": False,
            },
        }
        worker, worker_thread, worker_url = self._start_fake_worker()
        old_worker_url = os.environ.get("PI_WORKER_URL")
        old_worker_token = os.environ.get("PI_AGENT_WORKER_TOKEN")
        os.environ["PI_WORKER_URL"] = worker_url
        os.environ["PI_AGENT_WORKER_TOKEN"] = "worker-token"
        try:
            goal = self._create_goal()
            preflight_proposal = self._propose_step(goal["goal_id"])
            ok_status, _ = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/approve-proposal",
                {"step_id": preflight_proposal["step_id"], "proposal_hash": preflight_proposal["proposal_hash"]},
            )
            self.assertEqual(200, ok_status)
            run_status, run_payload = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/run-approved-step",
                {"step_id": preflight_proposal["step_id"], "proposal_hash": preflight_proposal["proposal_hash"]},
            )
            self.assertEqual(200, run_status)
            self.assertEqual("reviewing", run_payload["goal"]["phase"])

            propose_status, propose_payload = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/messages",
                {
                    "message": "Generate a hypothesis from the public preflight card.",
                    "command": "propose_hypothesis",
                    "command_args": {
                        "goal": "improve aggregate fundus model",
                        "evidence_bundle": {
                            "cards": [
                                {
                                    "type": "DataAnalysisCard",
                                    "card_id": "dataset-preflight",
                                    "summary": "Dataset preflight passed aggregate checks.",
                                    "metrics": {"n_rows": 20},
                                }
                            ]
                        },
                    },
                    "evidence_refs": ["dataset-preflight"],
                },
            )
            self.assertEqual(200, propose_status)
            llm_proposal = propose_payload["proposal"]

            approve_status, _ = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/approve-proposal",
                {"step_id": llm_proposal["step_id"], "proposal_hash": llm_proposal["proposal_hash"]},
            )
            self.assertEqual(200, approve_status)

            FakeWorkerHandler.payload = {
                "status": "insufficient_evidence",
                "command": "propose_hypothesis",
                "error": "insufficient_evidence",
            }
            blocked_status, blocked_payload = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/run-approved-step",
                {"step_id": llm_proposal["step_id"], "proposal_hash": llm_proposal["proposal_hash"]},
            )

            self.assertEqual(200, blocked_status)
            self.assertEqual("blocked", blocked_payload["goal"]["phase"])
            self.assertEqual("insufficient_evidence", blocked_payload["goal"]["blocked_reason"])
            self.assertEqual("insufficient_evidence", blocked_payload["worker_result"]["status"])

            _, events_payload = self._request("GET", f"/api/goals/{goal['goal_id']}/events?cursor=0")
            event_types = [event["event_type"] for event in events_payload["events"]]
            self.assertIn("step_result_card", event_types)
            self.assertIn("insufficient_evidence", event_types)
            self.assertNotIn("P12345", str(events_payload))
            self.assertNotIn("/data/", str(events_payload))
            self.assertNotIn("patient_id", str(events_payload))
        finally:
            FakeWorkerHandler.payload = old_payload
            worker.shutdown()
            worker.server_close()
            worker_thread.join(timeout=5)
            if old_worker_url is None:
                os.environ.pop("PI_WORKER_URL", None)
            else:
                os.environ["PI_WORKER_URL"] = old_worker_url
            if old_worker_token is None:
                os.environ.pop("PI_AGENT_WORKER_TOKEN", None)
            else:
                os.environ["PI_AGENT_WORKER_TOKEN"] = old_worker_token

    def test_insufficient_evidence_response_with_invalid_public_card_is_protocol_error(self) -> None:
        old_payload = FakeWorkerHandler.payload
        FakeWorkerHandler.payload = {
            "status": "ok",
            "command": "analyze_data",
            "public_output_type": "DataAnalysisCard",
            "public_card": {
                "card_id": "dataset-preflight",
                "title": "Dataset preflight",
                "analysis_type": "dataset_preflight",
                "status": "ok",
                "summary": "Dataset preflight passed aggregate checks.",
                "metrics": {"n_rows": 20},
                "tables": [],
                "caveats": [],
                "suppression_applied": False,
            },
        }
        worker, worker_thread, worker_url = self._start_fake_worker()
        old_worker_url = os.environ.get("PI_WORKER_URL")
        old_worker_token = os.environ.get("PI_AGENT_WORKER_TOKEN")
        os.environ["PI_WORKER_URL"] = worker_url
        os.environ["PI_AGENT_WORKER_TOKEN"] = "worker-token"
        try:
            goal = self._create_goal()
            preflight_proposal = self._propose_step(goal["goal_id"])
            ok_status, _ = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/approve-proposal",
                {"step_id": preflight_proposal["step_id"], "proposal_hash": preflight_proposal["proposal_hash"]},
            )
            self.assertEqual(200, ok_status)
            run_status, _ = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/run-approved-step",
                {"step_id": preflight_proposal["step_id"], "proposal_hash": preflight_proposal["proposal_hash"]},
            )
            self.assertEqual(200, run_status)

            propose_status, propose_payload = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/messages",
                {
                    "message": "Generate a hypothesis from the public preflight card.",
                    "command": "propose_hypothesis",
                    "command_args": {"goal": "improve aggregate fundus model"},
                    "evidence_refs": ["dataset-preflight"],
                },
            )
            self.assertEqual(200, propose_status)
            llm_proposal = propose_payload["proposal"]
            approve_status, _ = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/approve-proposal",
                {"step_id": llm_proposal["step_id"], "proposal_hash": llm_proposal["proposal_hash"]},
            )
            self.assertEqual(200, approve_status)

            FakeWorkerHandler.payload = {
                "status": "insufficient_evidence",
                "command": "propose_hypothesis",
                "public_output_type": "DataAnalysisCard",
                "error": "insufficient_evidence",
                "public_card": {
                    "card_id": "bad-small-card",
                    "title": "Invalid evidence card",
                    "analysis_type": "dataset_preflight",
                    "status": "blocked",
                    "summary": "This malformed card must not be recorded.",
                    "metrics": {"n_rows": 2},
                    "tables": [{"name": "split_counts", "rows": [{"split": "suppressed", "n": "suppressed"}]}],
                    "caveats": [],
                    "suppression_applied": True,
                },
            }
            blocked_status, blocked_payload = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/run-approved-step",
                {"step_id": llm_proposal["step_id"], "proposal_hash": llm_proposal["proposal_hash"]},
            )

            self.assertEqual(502, blocked_status)
            self.assertEqual("worker_protocol_error", blocked_payload["error"])
            self.assertEqual("blocked", blocked_payload["goal"]["phase"])
            self.assertNotIn("bad-small-card", str(blocked_payload))
            self.assertNotIn("n_rows", str(blocked_payload))

            _, events_payload = self._request("GET", f"/api/goals/{goal['goal_id']}/events?cursor=0")
            event_types = [event["event_type"] for event in events_payload["events"]]
            self.assertNotIn("insufficient_evidence", event_types)
            self.assertNotIn("bad-small-card", str(events_payload))
            self.assertNotIn("This malformed card must not be recorded.", str(events_payload))
        finally:
            FakeWorkerHandler.payload = old_payload
            worker.shutdown()
            worker.server_close()
            worker_thread.join(timeout=5)
            if old_worker_url is None:
                os.environ.pop("PI_WORKER_URL", None)
            else:
                os.environ["PI_WORKER_URL"] = old_worker_url
            if old_worker_token is None:
                os.environ.pop("PI_AGENT_WORKER_TOKEN", None)
            else:
                os.environ["PI_AGENT_WORKER_TOKEN"] = old_worker_token

    def test_needs_review_preflight_blocks_llm_proposal_until_acknowledged(self) -> None:
        old_payload = FakeWorkerHandler.payload
        FakeWorkerHandler.payload = {
            "status": "ok",
            "command": "analyze_data",
            "public_output_type": "DataAnalysisCard",
            "public_card": {
                "card_id": "dataset-preflight",
                "title": "Dataset preflight",
                "analysis_type": "dataset_preflight",
                "status": "needs_review",
                "summary": "Dataset preflight found duplicate hashes that need operator review.",
                "metrics": {"n_rows": 20, "cross_split_duplicate_hash_count": "suppressed"},
                "tables": [],
                "caveats": [
                    "Duplicate hashes require review before hypothesis generation.",
                    "Small leakage counts are suppressed before release.",
                ],
                "suppression_applied": True,
            },
        }
        worker, worker_thread, worker_url = self._start_fake_worker()
        old_worker_url = os.environ.get("PI_WORKER_URL")
        old_worker_token = os.environ.get("PI_AGENT_WORKER_TOKEN")
        os.environ["PI_WORKER_URL"] = worker_url
        os.environ["PI_AGENT_WORKER_TOKEN"] = "worker-token"
        try:
            goal = self._create_goal()
            preflight_proposal = self._propose_step(goal["goal_id"])
            approve_status, _ = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/approve-proposal",
                {"step_id": preflight_proposal["step_id"], "proposal_hash": preflight_proposal["proposal_hash"]},
            )
            self.assertEqual(200, approve_status)
            run_status, run_payload = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/run-approved-step",
                {"step_id": preflight_proposal["step_id"], "proposal_hash": preflight_proposal["proposal_hash"]},
            )
            self.assertEqual(200, run_status)
            self.assertEqual("reviewing", run_payload["goal"]["phase"])
            self.assertEqual("needs_review", run_payload["worker_result"]["public_card"]["status"])

            blocked_status, blocked_payload = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/messages",
                {
                    "message": "Generate a hypothesis from unresolved preflight review.",
                    "command": "propose_hypothesis",
                    "command_args": {
                        "goal": "improve aggregate fundus model",
                        "evidence_bundle": {
                            "cards": [
                                {
                                    "type": "DataAnalysisCard",
                                    "card_id": "dataset-preflight",
                                    "summary": "Dataset preflight found duplicate hashes.",
                                    "metrics": {"n_rows": 20},
                                }
                            ]
                        },
                    },
                    "evidence_refs": ["dataset-preflight"],
                },
            )
            self.assertEqual(409, blocked_status)
            self.assertEqual("data_preflight_review_required", blocked_payload["error"])

            ack_status, ack_payload = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/acknowledge-data-review",
                {"reason": "operator reviewed aggregate duplicate-hash caveat"},
            )
            self.assertEqual(200, ack_status)
            self.assertEqual("data_preflight_review_acknowledged", ack_payload["event"]["event_type"])

            propose_status, propose_payload = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/messages",
                {
                    "message": "Generate a hypothesis after preflight review acknowledgement.",
                    "command": "propose_hypothesis",
                    "command_args": {
                        "goal": "improve aggregate fundus model",
                        "evidence_bundle": {
                            "cards": [
                                {
                                    "type": "DataAnalysisCard",
                                    "card_id": "dataset-preflight",
                                    "summary": "Dataset preflight duplicate hash caveat was acknowledged.",
                                    "metrics": {"n_rows": 20},
                                }
                            ]
                        },
                    },
                    "evidence_refs": ["dataset-preflight", ack_payload["event"]["event_id"]],
                },
            )
            self.assertEqual(200, propose_status)
            self.assertEqual("propose_hypothesis", propose_payload["proposal"]["command"])

            _, events_payload = self._request("GET", f"/api/goals/{goal['goal_id']}/events?cursor=0")
            event_types = [event["event_type"] for event in events_payload["events"]]
            self.assertIn("data_preflight_review_acknowledged", event_types)
            self.assertIn("step_proposed", event_types)
            self.assertNotIn("P12345", str(events_payload))
            self.assertNotIn("/data/", str(events_payload))
            self.assertNotIn("patient_id", str(events_payload))
        finally:
            FakeWorkerHandler.payload = old_payload
            worker.shutdown()
            worker.server_close()
            worker_thread.join(timeout=5)
            if old_worker_url is None:
                os.environ.pop("PI_WORKER_URL", None)
            else:
                os.environ["PI_WORKER_URL"] = old_worker_url
            if old_worker_token is None:
                os.environ.pop("PI_AGENT_WORKER_TOKEN", None)
            else:
                os.environ["PI_AGENT_WORKER_TOKEN"] = old_worker_token

    def test_acknowledge_data_review_rejects_private_reason_without_echoing_it(self) -> None:
        old_payload = FakeWorkerHandler.payload
        FakeWorkerHandler.payload = {
            "status": "ok",
            "command": "analyze_data",
            "public_output_type": "DataAnalysisCard",
            "public_card": {
                "card_id": "dataset-preflight",
                "title": "Dataset preflight",
                "analysis_type": "dataset_preflight",
                "status": "needs_review",
                "summary": "Dataset preflight found duplicate hashes that need operator review.",
                "metrics": {"n_rows": 20, "cross_split_duplicate_hash_count": "suppressed"},
                "tables": [],
                "caveats": [
                    "Duplicate hashes require review before hypothesis generation.",
                    "Small leakage counts are suppressed before release.",
                ],
                "suppression_applied": True,
            },
        }
        worker, worker_thread, worker_url = self._start_fake_worker()
        old_worker_url = os.environ.get("PI_WORKER_URL")
        old_worker_token = os.environ.get("PI_AGENT_WORKER_TOKEN")
        os.environ["PI_WORKER_URL"] = worker_url
        os.environ["PI_AGENT_WORKER_TOKEN"] = "worker-token"
        try:
            goal = self._create_goal()
            preflight_proposal = self._propose_step(goal["goal_id"])
            approve_status, _ = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/approve-proposal",
                {"step_id": preflight_proposal["step_id"], "proposal_hash": preflight_proposal["proposal_hash"]},
            )
            self.assertEqual(200, approve_status)
            run_status, _ = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/run-approved-step",
                {"step_id": preflight_proposal["step_id"], "proposal_hash": preflight_proposal["proposal_hash"]},
            )
            self.assertEqual(200, run_status)

            ack_status, ack_payload = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/acknowledge-data-review",
                {"reason": "operator reviewed /data/fundus/P12345.png"},
            )

            self.assertEqual(400, ack_status)
            self.assertEqual("public_payload_rejected", ack_payload["error"])
            self.assertNotIn("P12345", str(ack_payload))
            self.assertNotIn("/data/fundus", str(ack_payload))

            _, events_payload = self._request("GET", f"/api/goals/{goal['goal_id']}/events?cursor=0")
            event_types = [event["event_type"] for event in events_payload["events"]]
            self.assertNotIn("data_preflight_review_acknowledged", event_types)
            self.assertNotIn("P12345", str(events_payload))
            self.assertNotIn("/data/fundus", str(events_payload))
        finally:
            FakeWorkerHandler.payload = old_payload
            worker.shutdown()
            worker.server_close()
            worker_thread.join(timeout=5)
            if old_worker_url is None:
                os.environ.pop("PI_WORKER_URL", None)
            else:
                os.environ["PI_WORKER_URL"] = old_worker_url
            if old_worker_token is None:
                os.environ.pop("PI_AGENT_WORKER_TOKEN", None)
            else:
                os.environ["PI_AGENT_WORKER_TOKEN"] = old_worker_token

    def test_finalize_report_rejects_non_ok_evidence_before_worker_call(self) -> None:
        old_payload = FakeWorkerHandler.payload
        FakeWorkerHandler.payload = {
            "status": "ok",
            "command": "analyze_data",
            "public_output_type": "DataAnalysisCard",
            "public_card": {
                "card_id": "dataset-preflight",
                "title": "Dataset preflight",
                "analysis_type": "dataset_preflight",
                "status": "needs_review",
                "summary": "Dataset preflight found aggregate caveats that need operator review.",
                "metrics": {"n_rows": 20},
                "tables": [],
                "caveats": ["Resolve this before final reporting."],
                "suppression_applied": False,
            },
        }
        worker, worker_thread, worker_url = self._start_fake_worker()
        old_worker_url = os.environ.get("PI_WORKER_URL")
        old_worker_token = os.environ.get("PI_AGENT_WORKER_TOKEN")
        os.environ["PI_WORKER_URL"] = worker_url
        os.environ["PI_AGENT_WORKER_TOKEN"] = "worker-token"
        try:
            goal = self._create_goal()
            proposal = self._propose_step(goal["goal_id"])
            approve_status, _ = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/approve-proposal",
                {"step_id": proposal["step_id"], "proposal_hash": proposal["proposal_hash"]},
            )
            self.assertEqual(200, approve_status)
            run_status, run_payload = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/run-approved-step",
                {"step_id": proposal["step_id"], "proposal_hash": proposal["proposal_hash"]},
            )
            self.assertEqual(200, run_status)
            self.assertEqual("reviewing", run_payload["goal"]["phase"])
            self.assertEqual("needs_review", run_payload["worker_result"]["public_card"]["status"])

            FakeWorkerHandler.last_body = {}
            FakeWorkerHandler.payload = {
                "status": "ok",
                "command": "finalize_report",
                "public_output_type": "PublicReportCard",
                "public_report": {
                    "report_id": "pub-report-final",
                    "title": "Premature final report",
                    "status": "ok",
                    "summary": "This fake worker response must not be requested.",
                    "sections": [],
                    "source_card_ids": ["dataset-preflight"],
                    "charts": [],
                    "caveats": [],
                },
            }
            final_status, final_payload = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/finalize-report",
                {"title": "Premature final report"},
            )

            self.assertEqual(409, final_status)
            self.assertEqual("report_evidence_not_ready", final_payload["error"])
            self.assertEqual("reviewing", final_payload["goal"]["phase"])
            self.assertEqual({}, FakeWorkerHandler.last_body)

            _, events_payload = self._request("GET", f"/api/goals/{goal['goal_id']}/events?cursor=0")
            event_types = [event["event_type"] for event in events_payload["events"]]
            self.assertNotIn("final_report_ready", event_types)
            self.assertNotIn("Premature final report", str(events_payload))
            self.assertNotIn("P12345", str(events_payload))
            self.assertNotIn("/data/", str(events_payload))
        finally:
            FakeWorkerHandler.payload = old_payload
            worker.shutdown()
            worker.server_close()
            worker_thread.join(timeout=5)
            if old_worker_url is None:
                os.environ.pop("PI_WORKER_URL", None)
            else:
                os.environ["PI_WORKER_URL"] = old_worker_url
            if old_worker_token is None:
                os.environ.pop("PI_AGENT_WORKER_TOKEN", None)
            else:
                os.environ["PI_AGENT_WORKER_TOKEN"] = old_worker_token

    def test_finalize_report_allows_acknowledged_needs_review_evidence(self) -> None:
        old_payload = FakeWorkerHandler.payload
        FakeWorkerHandler.payload = {
            "status": "ok",
            "command": "analyze_data",
            "public_output_type": "DataAnalysisCard",
            "public_card": {
                "card_id": "dataset-preflight",
                "title": "Dataset preflight",
                "analysis_type": "dataset_preflight",
                "status": "needs_review",
                "summary": "Dataset preflight found aggregate caveats that need operator review.",
                "metrics": {"n_rows": 20, "cross_split_duplicate_hash_count": "suppressed"},
                "tables": [],
                "caveats": ["Resolve this before final reporting."],
                "suppression_applied": True,
            },
        }
        worker, worker_thread, worker_url = self._start_fake_worker()
        old_worker_url = os.environ.get("PI_WORKER_URL")
        old_worker_token = os.environ.get("PI_AGENT_WORKER_TOKEN")
        os.environ["PI_WORKER_URL"] = worker_url
        os.environ["PI_AGENT_WORKER_TOKEN"] = "worker-token"
        try:
            goal = self._create_goal()
            proposal = self._propose_step(goal["goal_id"])
            approve_status, _ = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/approve-proposal",
                {"step_id": proposal["step_id"], "proposal_hash": proposal["proposal_hash"]},
            )
            self.assertEqual(200, approve_status)
            run_status, run_payload = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/run-approved-step",
                {"step_id": proposal["step_id"], "proposal_hash": proposal["proposal_hash"]},
            )
            self.assertEqual(200, run_status)
            self.assertEqual("reviewing", run_payload["goal"]["phase"])

            ack_status, ack_payload = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/acknowledge-data-review",
                {"reason": "operator reviewed aggregate duplicate-hash caveat"},
            )
            self.assertEqual(200, ack_status)
            preflight_event_id = ack_payload["event"]["public_payload"]["preflight_event_id"]

            FakeWorkerHandler.last_body = {}
            FakeWorkerHandler.payload = {
                "status": "ok",
                "command": "finalize_report",
                "public_output_type": "PublicReportCard",
                "public_report": {
                    "report_id": "pub-report-final",
                    "title": "Acknowledged final report",
                    "status": "ok",
                    "summary": "Final report includes acknowledged aggregate caveat.",
                    "sections": [
                        {
                            "section_type": "data_preflight_review_acknowledged",
                            "event_id": ack_payload["event"]["event_id"],
                            "title": "Data preflight review acknowledgement",
                            "summary": "operator reviewed aggregate duplicate-hash caveat",
                        }
                    ],
                    "source_card_ids": ["dataset-preflight"],
                    "charts": [],
                    "caveats": [],
                },
            }
            final_status, final_payload = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/finalize-report",
                {"title": "Acknowledged final report"},
            )

            self.assertEqual(200, final_status, msg=str(final_payload))
            self.assertEqual("completed", final_payload["goal"]["phase"])
            self.assertEqual("finalize_report", FakeWorkerHandler.last_body["command"])
            sent_payload = FakeWorkerHandler.last_body["payload"]
            self.assertEqual("needs_review", sent_payload["cards"][0]["status"])
            self.assertEqual(preflight_event_id, sent_payload["cards"][0]["source_event_id"])
            self.assertTrue(
                any(
                    event.get("event_type") == "data_preflight_review_acknowledged"
                    and event.get("public_payload", {}).get("preflight_event_id") == preflight_event_id
                    for event in sent_payload["events"]
                )
            )

            _, events_payload = self._request("GET", f"/api/goals/{goal['goal_id']}/events?cursor=0")
            event_types = [event["event_type"] for event in events_payload["events"]]
            self.assertIn("data_preflight_review_acknowledged", event_types)
            self.assertIn("final_report_ready", event_types)
            self.assertNotIn("P12345", str(events_payload))
            self.assertNotIn("/data/", str(events_payload))
        finally:
            FakeWorkerHandler.payload = old_payload
            worker.shutdown()
            worker.server_close()
            worker_thread.join(timeout=5)
            if old_worker_url is None:
                os.environ.pop("PI_WORKER_URL", None)
            else:
                os.environ["PI_WORKER_URL"] = old_worker_url
            if old_worker_token is None:
                os.environ.pop("PI_AGENT_WORKER_TOKEN", None)
            else:
                os.environ["PI_AGENT_WORKER_TOKEN"] = old_worker_token

    def test_finalize_report_omits_stale_acknowledgement_for_superseded_preflight(self) -> None:
        old_payload = FakeWorkerHandler.payload
        FakeWorkerHandler.payload = {
            "status": "ok",
            "command": "analyze_data",
            "public_output_type": "DataAnalysisCard",
            "public_card": {
                "card_id": "dataset-preflight",
                "title": "Dataset preflight",
                "analysis_type": "dataset_preflight",
                "status": "needs_review",
                "summary": "Older preflight found aggregate caveats that need operator review.",
                "metrics": {"n_rows": 20, "cross_split_duplicate_hash_count": "suppressed"},
                "tables": [],
                "caveats": ["Resolve this before final reporting."],
                "suppression_applied": True,
            },
        }
        worker, worker_thread, worker_url = self._start_fake_worker()
        old_worker_url = os.environ.get("PI_WORKER_URL")
        old_worker_token = os.environ.get("PI_AGENT_WORKER_TOKEN")
        os.environ["PI_WORKER_URL"] = worker_url
        os.environ["PI_AGENT_WORKER_TOKEN"] = "worker-token"
        try:
            goal = self._create_goal()
            first_proposal = self._propose_step(goal["goal_id"])
            approve_status, _ = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/approve-proposal",
                {"step_id": first_proposal["step_id"], "proposal_hash": first_proposal["proposal_hash"]},
            )
            self.assertEqual(200, approve_status)
            first_run_status, _ = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/run-approved-step",
                {"step_id": first_proposal["step_id"], "proposal_hash": first_proposal["proposal_hash"]},
            )
            self.assertEqual(200, first_run_status)
            ack_status, ack_payload = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/acknowledge-data-review",
                {"reason": "operator reviewed superseded duplicate-hash caveat"},
            )
            self.assertEqual(200, ack_status)
            old_preflight_event_id = ack_payload["event"]["public_payload"]["preflight_event_id"]

            FakeWorkerHandler.payload = {
                "status": "ok",
                "command": "analyze_data",
                "public_output_type": "DataAnalysisCard",
                "public_card": {
                    "card_id": "dataset-preflight",
                    "title": "Dataset preflight",
                    "analysis_type": "dataset_preflight",
                    "status": "ok",
                    "summary": "Latest preflight passed aggregate checks.",
                    "metrics": {"n_rows": 22},
                    "tables": [],
                    "caveats": [],
                    "suppression_applied": False,
                },
            }
            second_proposal = self._propose_step(goal["goal_id"])
            second_approve_status, _ = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/approve-proposal",
                {"step_id": second_proposal["step_id"], "proposal_hash": second_proposal["proposal_hash"]},
            )
            self.assertEqual(200, second_approve_status)
            second_run_status, _ = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/run-approved-step",
                {"step_id": second_proposal["step_id"], "proposal_hash": second_proposal["proposal_hash"]},
            )
            self.assertEqual(200, second_run_status)

            FakeWorkerHandler.last_body = {}
            FakeWorkerHandler.payload = {
                "status": "ok",
                "command": "finalize_report",
                "public_output_type": "PublicReportCard",
                "public_report": {
                    "report_id": "pub-report-final",
                    "title": "Latest final report",
                    "status": "ok",
                    "summary": "Final report from latest aggregate preflight.",
                    "sections": [],
                    "source_card_ids": ["dataset-preflight"],
                    "charts": [],
                    "caveats": [],
                },
            }
            final_status, final_payload = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/finalize-report",
                {"title": "Latest final report"},
            )

            self.assertEqual(200, final_status, msg=str(final_payload))
            sent_payload = FakeWorkerHandler.last_body["payload"]
            self.assertEqual(1, len(sent_payload["cards"]))
            self.assertEqual("ok", sent_payload["cards"][0]["status"])
            self.assertEqual("Latest preflight passed aggregate checks.", sent_payload["cards"][0]["summary"])
            self.assertNotEqual(old_preflight_event_id, sent_payload["cards"][0]["source_event_id"])
            self.assertFalse(
                any(event.get("event_type") == "data_preflight_review_acknowledged" for event in sent_payload["events"])
            )
            self.assertNotIn("superseded duplicate-hash caveat", str(sent_payload))
        finally:
            FakeWorkerHandler.payload = old_payload
            worker.shutdown()
            worker.server_close()
            worker_thread.join(timeout=5)
            if old_worker_url is None:
                os.environ.pop("PI_WORKER_URL", None)
            else:
                os.environ["PI_WORKER_URL"] = old_worker_url
            if old_worker_token is None:
                os.environ.pop("PI_AGENT_WORKER_TOKEN", None)
            else:
                os.environ["PI_AGENT_WORKER_TOKEN"] = old_worker_token

    def test_run_llm_step_records_public_event_returned_by_worker(self) -> None:
        old_payload = FakeWorkerHandler.payload
        FakeWorkerHandler.payload = {
            "status": "ok",
            "command": "analyze_data",
            "public_output_type": "DataAnalysisCard",
            "public_card": {
                "card_id": "dataset-preflight",
                "title": "Dataset preflight",
                "analysis_type": "dataset_preflight",
                "status": "ok",
                "summary": "Dataset preflight passed aggregate checks.",
                "metrics": {"n_rows": 20},
                "tables": [],
                "caveats": [],
                "suppression_applied": False,
            },
        }
        worker, worker_thread, worker_url = self._start_fake_worker()
        old_worker_url = os.environ.get("PI_WORKER_URL")
        old_worker_token = os.environ.get("PI_AGENT_WORKER_TOKEN")
        os.environ["PI_WORKER_URL"] = worker_url
        os.environ["PI_AGENT_WORKER_TOKEN"] = "worker-token"
        try:
            goal = self._create_goal()
            preflight_proposal = self._propose_step(goal["goal_id"])
            ok_status, _ = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/approve-proposal",
                {"step_id": preflight_proposal["step_id"], "proposal_hash": preflight_proposal["proposal_hash"]},
            )
            self.assertEqual(200, ok_status)
            run_status, run_payload = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/run-approved-step",
                {"step_id": preflight_proposal["step_id"], "proposal_hash": preflight_proposal["proposal_hash"]},
            )
            self.assertEqual(200, run_status)
            self.assertEqual("reviewing", run_payload["goal"]["phase"])

            propose_status, propose_payload = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/messages",
                {
                    "message": "Generate a hypothesis from the public preflight card.",
                    "command": "propose_hypothesis",
                    "command_args": {
                        "goal": "improve aggregate fundus model",
                        "evidence_bundle": {
                            "cards": [
                                {
                                    "type": "DataAnalysisCard",
                                    "card_id": "dataset-preflight",
                                    "summary": "Dataset preflight passed aggregate checks.",
                                    "metrics": {"n_rows": 20},
                                }
                            ]
                        },
                    },
                    "evidence_refs": ["dataset-preflight"],
                },
            )
            self.assertEqual(200, propose_status)
            llm_proposal = propose_payload["proposal"]

            approve_status, _ = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/approve-proposal",
                {"step_id": llm_proposal["step_id"], "proposal_hash": llm_proposal["proposal_hash"]},
            )
            self.assertEqual(200, approve_status)

            FakeWorkerHandler.payload = {
                "status": "ok",
                "command": "propose_hypothesis",
                "public_output_type": "PublicEventEnvelope",
                "public_event": {"text": "Hypothesis: tune aggregate augmentation after dataset preflight."},
            }
            llm_status, llm_payload = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/run-approved-step",
                {"step_id": llm_proposal["step_id"], "proposal_hash": llm_proposal["proposal_hash"]},
            )

            self.assertEqual(200, llm_status)
            self.assertEqual("reviewing", llm_payload["goal"]["phase"])
            self.assertEqual("ok", llm_payload["worker_result"]["status"])

            _, events_payload = self._request("GET", f"/api/goals/{goal['goal_id']}/events?cursor=0")
            event_types = [event["event_type"] for event in events_payload["events"]]
            self.assertIn("llm_public_event", event_types)
            llm_events = [event for event in events_payload["events"] if event["event_type"] == "llm_public_event"]
            self.assertEqual(
                "Hypothesis: tune aggregate augmentation after dataset preflight.",
                llm_events[-1]["public_payload"]["public_event"]["text"],
            )
            self.assertNotIn("P12345", str(events_payload))
            self.assertNotIn("/data/", str(events_payload))
            self.assertNotIn("patient_id", str(events_payload))
        finally:
            FakeWorkerHandler.payload = old_payload
            worker.shutdown()
            worker.server_close()
            worker_thread.join(timeout=5)
            if old_worker_url is None:
                os.environ.pop("PI_WORKER_URL", None)
            else:
                os.environ["PI_WORKER_URL"] = old_worker_url
            if old_worker_token is None:
                os.environ.pop("PI_AGENT_WORKER_TOKEN", None)
            else:
                os.environ["PI_AGENT_WORKER_TOKEN"] = old_worker_token

    def test_real_worker_multi_step_data_analysis_loop_finalizes_public_report(self) -> None:
        backend = CapturingLLMBackend("Hypothesis: use aggregate metrics and error counts to choose one safe next step.")
        with TemporaryDirectory() as data_dir:
            manifest = Path(data_dir) / "manifest.csv"
            manifest.write_text(
                "patient_id,image_path,image_hash,split,label\n"
                "P10001,/data/fundus/a.png,h1,train,0\n"
                "P10002,/data/fundus/b.png,h2,train,0\n"
                "P10003,/data/fundus/c.png,h3,train,0\n"
                "P10004,/data/fundus/d.png,h4,train,1\n"
                "P10005,/data/fundus/e.png,h5,train,1\n"
                "P10006,/data/fundus/f.png,h6,train,1\n"
                "P10007,/data/fundus/g.png,h7,val,0\n"
                "P10008,/data/fundus/h.png,h8,val,1\n"
                "P10009,/data/fundus/i.png,h9,test,0\n"
                "P10010,/data/fundus/j.png,h10,test,1\n",
                encoding="utf-8",
            )
            metrics = Path(data_dir) / "metrics.json"
            metrics.write_text(
                json.dumps({"auc": 0.731, "accuracy": 0.81, "sensitivity": 0.76, "specificity": 0.84}),
                encoding="utf-8",
            )
            worker = ThreadingHTTPServer(
                ("127.0.0.1", 0),
                make_worker_handler(
                    token="worker-token",
                    allowed_clients={"127.0.0.1"},
                    dataset_manifests={"synthetic-demo": manifest},
                    metrics_files={"baseline-metrics": metrics},
                    llm_backend=backend,
                ),
            )
            worker_thread = threading.Thread(target=worker.serve_forever, daemon=True)
            worker_thread.start()
            worker_host, worker_port = worker.server_address
            old_worker_url = os.environ.get("PI_WORKER_URL")
            old_worker_token = os.environ.get("PI_AGENT_WORKER_TOKEN")
            os.environ["PI_WORKER_URL"] = f"http://{worker_host}:{worker_port}"
            os.environ["PI_AGENT_WORKER_TOKEN"] = "worker-token"
            try:
                goal = self._create_goal()

                def propose_approve_run(
                    *,
                    command: str,
                    command_args: dict[str, Any],
                    evidence_refs: list[str],
                    message: str,
                ) -> dict[str, Any]:
                    propose_status, propose_payload = self._request(
                        "POST",
                        f"/api/goals/{goal['goal_id']}/messages",
                        {
                            "message": message,
                            "command": command,
                            "command_args": command_args,
                            "evidence_refs": evidence_refs,
                        },
                    )
                    self.assertEqual(200, propose_status, msg=str(propose_payload))
                    proposal = propose_payload["proposal"]
                    approve_status, approve_payload = self._request(
                        "POST",
                        f"/api/goals/{goal['goal_id']}/approve-proposal",
                        {"step_id": proposal["step_id"], "proposal_hash": proposal["proposal_hash"]},
                    )
                    self.assertEqual(200, approve_status, msg=str(approve_payload))
                    run_status, run_payload = self._request(
                        "POST",
                        f"/api/goals/{goal['goal_id']}/run-approved-step",
                        {"step_id": proposal["step_id"], "proposal_hash": proposal["proposal_hash"]},
                    )
                    self.assertEqual(200, run_status, msg=str(run_payload))
                    self.assertEqual("reviewing", run_payload["goal"]["phase"])
                    return run_payload

                preflight = propose_approve_run(
                    command="analyze_data",
                    command_args={"manifest_id": "synthetic-demo"},
                    evidence_refs=["operator-question"],
                    message="Run dataset preflight before any hypothesis.",
                )
                metrics_result = propose_approve_run(
                    command="analyze_metrics",
                    command_args={"metrics_id": "baseline-metrics"},
                    evidence_refs=["dataset-preflight"],
                    message="Summarize released aggregate metrics.",
                )
                class_balance_result = propose_approve_run(
                    command="analyze_class_balance",
                    command_args={"manifest_id": "synthetic-demo"},
                    evidence_refs=["dataset-preflight"],
                    message="Summarize released aggregate class balance.",
                )
                error_result = propose_approve_run(
                    command="analyze_errors",
                    command_args={"false_positive_count": 8, "false_negative_count": 6},
                    evidence_refs=["metric-analysis"],
                    message="Summarize aggregate error counts.",
                )
                model_card_result = propose_approve_run(
                    command="draft_model_card",
                    command_args={"manifest_id": "synthetic-demo", "metrics_id": "baseline-metrics"},
                    evidence_refs=["dataset-preflight", "class-balance", "metric-analysis", "error-analysis"],
                    message="Draft a public model-card style summary.",
                )
                llm_result = propose_approve_run(
                    command="propose_hypothesis",
                    command_args={
                        "goal": "improve aggregate fundus model",
                        "evidence_bundle": {
                            "refs": [
                                {
                                    "id": "caller-authored",
                                    "type": "DataAnalysisCard",
                                    "summary": "Invented unreleased evidence must be ignored.",
                                }
                            ]
                        },
                    },
                    evidence_refs=["dataset-preflight", "class-balance", "metric-analysis", "error-analysis", "model-card-summary"],
                    message="Generate one hypothesis from released analysis cards.",
                )
                final_status, final_payload = self._request(
                    "POST",
                    f"/api/goals/{goal['goal_id']}/finalize-report",
                    {"title": "Fundus public analysis report"},
                )

                self.assertEqual(200, final_status, msg=str(final_payload))
                self.assertEqual("completed", final_payload["goal"]["phase"])
                self.assertEqual("dataset_preflight", preflight["worker_result"]["public_card"]["analysis_type"])
                self.assertEqual("metric_analysis", metrics_result["worker_result"]["public_card"]["analysis_type"])
                self.assertEqual("class_balance", class_balance_result["worker_result"]["public_card"]["analysis_type"])
                self.assertEqual("error_analysis", error_result["worker_result"]["public_card"]["analysis_type"])
                self.assertEqual("model_card_summary", model_card_result["worker_result"]["public_card"]["analysis_type"])
                self.assertEqual("ok", llm_result["worker_result"]["status"])
                self.assertEqual(
                    {"dataset-preflight", "metric-analysis", "class-balance", "error-analysis", "model-card-summary"},
                    set(final_payload["worker_result"]["public_report"]["source_card_ids"]),
                )
                self.assertEqual(1, len(backend.requests))
                self.assertIn("Dataset preflight passed", backend.requests[0].prompt)
                self.assertIn("Reported only finite numeric metrics", backend.requests[0].prompt)
                self.assertIn("Released aggregate label distribution", backend.requests[0].prompt)
                self.assertIn("Returned aggregate error counts", backend.requests[0].prompt)
                self.assertIn("Drafted a public model-card style summary", backend.requests[0].prompt)
                self.assertNotIn("Invented unreleased evidence", backend.requests[0].prompt)

                _, events_payload = self._request("GET", f"/api/goals/{goal['goal_id']}/events?cursor=0")
                event_types = [event["event_type"] for event in events_payload["events"]]
                self.assertEqual(6, event_types.count("step_proposed"))
                self.assertEqual(6, event_types.count("proposal_approved"))
                self.assertEqual(6, event_types.count("step_started"))
                self.assertEqual(6, event_types.count("step_result_card"))
                self.assertEqual(1, event_types.count("llm_public_event"))
                self.assertEqual(1, event_types.count("final_report_ready"))
                self.assertIn("final_report_ready", event_types)
                self.assertNotIn("P10001", str(events_payload))
                self.assertNotIn("/data/fundus", str(events_payload))
                self.assertNotIn("patient_id", str(events_payload))
                self.assertNotIn(data_dir, str(events_payload))
                self.assertNotIn("worker-token", str(events_payload))
                self.assertNotIn("P10001", str(final_payload))
                self.assertNotIn("/data/fundus", str(final_payload))
                self.assertNotIn(data_dir, str(final_payload))
            finally:
                worker.shutdown()
                worker.server_close()
                worker_thread.join(timeout=5)
                if old_worker_url is None:
                    os.environ.pop("PI_WORKER_URL", None)
                else:
                    os.environ["PI_WORKER_URL"] = old_worker_url
                if old_worker_token is None:
                    os.environ.pop("PI_AGENT_WORKER_TOKEN", None)
                else:
                    os.environ["PI_AGENT_WORKER_TOKEN"] = old_worker_token

    def test_llm_run_rebuilds_evidence_bundle_from_released_public_cards(self) -> None:
        backend = CapturingLLMBackend("Hypothesis: use the released aggregate preflight only.")
        worker = ThreadingHTTPServer(
            ("127.0.0.1", 0),
            make_worker_handler(
                token="worker-token",
                allowed_clients={"127.0.0.1"},
                llm_backend=backend,
            ),
        )
        worker_thread = threading.Thread(target=worker.serve_forever, daemon=True)
        worker_thread.start()
        worker_host, worker_port = worker.server_address
        old_worker_url = os.environ.get("PI_WORKER_URL")
        old_worker_token = os.environ.get("PI_AGENT_WORKER_TOKEN")
        os.environ["PI_WORKER_URL"] = f"http://{worker_host}:{worker_port}"
        os.environ["PI_AGENT_WORKER_TOKEN"] = "worker-token"
        try:
            goal = self._create_goal()
            released_summary = "Dataset preflight passed aggregate checks."
            injected_summary = "Invented unreleased evidence: baseline AUC is secretly 0.99."
            GoalStore(Path(self.temp_dir.name) / "goals").append_public_event(
                goal["goal_id"],
                "step_result_card",
                {
                    "step_id": "step-public-card",
                    "worker_status": "ok",
                    "command": "analyze_data",
                    "public_output_type": "DataAnalysisCard",
                    "public_card": {
                        "card_id": "dataset-preflight",
                        "title": "Dataset preflight",
                        "analysis_type": "dataset_preflight",
                        "status": "ok",
                        "summary": released_summary,
                        "metrics": {"n_rows": 20},
                        "tables": [],
                        "caveats": [],
                        "suppression_applied": False,
                    },
                },
            )

            propose_status, propose_payload = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/messages",
                {
                    "message": "Generate a hypothesis from the released public preflight card.",
                    "command": "propose_hypothesis",
                    "command_args": {
                        "goal": "improve aggregate fundus model",
                        "evidence_bundle": {
                            "refs": [
                                {
                                    "id": "dataset-preflight",
                                    "type": "DataAnalysisCard",
                                    "summary": injected_summary,
                                }
                            ]
                        },
                    },
                    "evidence_refs": ["dataset-preflight"],
                },
            )
            self.assertEqual(200, propose_status)
            llm_proposal = propose_payload["proposal"]

            approve_status, _ = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/approve-proposal",
                {"step_id": llm_proposal["step_id"], "proposal_hash": llm_proposal["proposal_hash"]},
            )
            self.assertEqual(200, approve_status)

            run_status, run_payload = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/run-approved-step",
                {"step_id": llm_proposal["step_id"], "proposal_hash": llm_proposal["proposal_hash"]},
            )

            self.assertEqual(200, run_status)
            self.assertEqual("ok", run_payload["worker_result"]["status"])
            self.assertEqual(1, len(backend.requests))
            prompt = backend.requests[0].prompt
            self.assertIn(released_summary, prompt)
            self.assertNotIn(injected_summary, prompt)
            self.assertIn('"refs"', prompt)
            self.assertNotIn('"cards"', prompt)
        finally:
            worker.shutdown()
            worker.server_close()
            worker_thread.join(timeout=5)
            if old_worker_url is None:
                os.environ.pop("PI_WORKER_URL", None)
            else:
                os.environ["PI_WORKER_URL"] = old_worker_url
            if old_worker_token is None:
                os.environ.pop("PI_AGENT_WORKER_TOKEN", None)
            else:
                os.environ["PI_AGENT_WORKER_TOKEN"] = old_worker_token

    def test_run_approved_step_blocks_goal_when_worker_card_is_blocked(self) -> None:
        old_payload = FakeWorkerHandler.payload
        FakeWorkerHandler.payload = {
            "status": "blocked",
            "command": "analyze_data",
            "public_output_type": "DataAnalysisCard",
            "public_card": {
                "card_id": "dataset-preflight",
                "title": "Dataset preflight",
                "analysis_type": "dataset_preflight",
                "status": "blocked",
                "summary": "Blocked because split leakage was detected in aggregate checks.",
                "metrics": {"n_rows": "suppressed", "overlap_patient_count": "suppressed"},
                "tables": [],
                "caveats": ["Small leakage counts are suppressed before release."],
                "suppression_applied": True,
            },
        }
        worker, worker_thread, worker_url = self._start_fake_worker()
        old_worker_url = os.environ.get("PI_WORKER_URL")
        old_worker_token = os.environ.get("PI_AGENT_WORKER_TOKEN")
        os.environ["PI_WORKER_URL"] = worker_url
        os.environ["PI_AGENT_WORKER_TOKEN"] = "worker-token"
        try:
            goal = self._create_goal()
            proposal = self._propose_step(goal["goal_id"])
            ok_status, _ = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/approve-proposal",
                {"step_id": proposal["step_id"], "proposal_hash": proposal["proposal_hash"]},
            )
            self.assertEqual(200, ok_status)

            run_status, run_payload = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/run-approved-step",
                {"step_id": proposal["step_id"], "proposal_hash": proposal["proposal_hash"]},
            )

            self.assertEqual(200, run_status)
            self.assertEqual("blocked", run_payload["goal"]["phase"])
            self.assertEqual("worker_step_blocked", run_payload["goal"]["blocked_reason"])

            _, events_payload = self._request("GET", f"/api/goals/{goal['goal_id']}/events?cursor=0")
            event_types = [event["event_type"] for event in events_payload["events"]]
            self.assertIn("step_result_card", event_types)
            self.assertIn("worker_step_blocked", event_types)
            self.assertNotIn("/data/", str(events_payload))
        finally:
            FakeWorkerHandler.payload = old_payload
            worker.shutdown()
            worker.server_close()
            worker_thread.join(timeout=5)
            if old_worker_url is None:
                os.environ.pop("PI_WORKER_URL", None)
            else:
                os.environ["PI_WORKER_URL"] = old_worker_url
            if old_worker_token is None:
                os.environ.pop("PI_AGENT_WORKER_TOKEN", None)
            else:
                os.environ["PI_AGENT_WORKER_TOKEN"] = old_worker_token

    def test_run_approved_step_blocks_goal_when_worker_status_is_failed(self) -> None:
        old_payload = FakeWorkerHandler.payload
        FakeWorkerHandler.payload = {
            "status": "failed",
            "command": "analyze_data",
            "error": "dataset_not_found",
        }
        worker, worker_thread, worker_url = self._start_fake_worker()
        old_worker_url = os.environ.get("PI_WORKER_URL")
        old_worker_token = os.environ.get("PI_AGENT_WORKER_TOKEN")
        os.environ["PI_WORKER_URL"] = worker_url
        os.environ["PI_AGENT_WORKER_TOKEN"] = "worker-token"
        try:
            goal = self._create_goal()
            proposal = self._propose_step(goal["goal_id"])
            ok_status, _ = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/approve-proposal",
                {"step_id": proposal["step_id"], "proposal_hash": proposal["proposal_hash"]},
            )
            self.assertEqual(200, ok_status)

            run_status, run_payload = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/run-approved-step",
                {"step_id": proposal["step_id"], "proposal_hash": proposal["proposal_hash"]},
            )

            self.assertEqual(200, run_status)
            self.assertEqual("blocked", run_payload["goal"]["phase"])
            self.assertEqual("worker_step_failed", run_payload["goal"]["blocked_reason"])
            self.assertEqual("failed", run_payload["worker_result"]["status"])

            _, events_payload = self._request("GET", f"/api/goals/{goal['goal_id']}/events?cursor=0")
            event_types = [event["event_type"] for event in events_payload["events"]]
            self.assertEqual(proposal["step_id"], run_payload["goal"]["approved_step_id"])
            self.assertNotIn("step_started", event_types)
            self.assertNotIn("step_result_card", event_types)
            self.assertIn("worker_step_failed", event_types)
            self.assertNotIn("reviewing", str(events_payload))
            self.assertNotIn("P12345", str(events_payload))
            self.assertNotIn("/data/", str(events_payload))
            self.assertNotIn("patient_id", str(events_payload))
        finally:
            FakeWorkerHandler.payload = old_payload
            worker.shutdown()
            worker.server_close()
            worker_thread.join(timeout=5)
            if old_worker_url is None:
                os.environ.pop("PI_WORKER_URL", None)
            else:
                os.environ["PI_WORKER_URL"] = old_worker_url
            if old_worker_token is None:
                os.environ.pop("PI_AGENT_WORKER_TOKEN", None)
            else:
                os.environ["PI_AGENT_WORKER_TOKEN"] = old_worker_token

    def test_worker_failed_status_preserves_approved_step_for_retry_without_start_event(self) -> None:
        old_payload = FakeWorkerHandler.payload
        FakeWorkerHandler.payload = {
            "status": "failed",
            "command": "analyze_data",
            "error": "dataset_not_found",
        }
        worker, worker_thread, worker_url = self._start_fake_worker()
        old_worker_url = os.environ.get("PI_WORKER_URL")
        old_worker_token = os.environ.get("PI_AGENT_WORKER_TOKEN")
        os.environ["PI_WORKER_URL"] = worker_url
        os.environ["PI_AGENT_WORKER_TOKEN"] = "worker-token"
        try:
            goal = self._create_goal()
            proposal = self._propose_step(goal["goal_id"])
            ok_status, _ = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/approve-proposal",
                {"step_id": proposal["step_id"], "proposal_hash": proposal["proposal_hash"]},
            )
            self.assertEqual(200, ok_status)

            failed_status, failed_payload = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/run-approved-step",
                {"step_id": proposal["step_id"], "proposal_hash": proposal["proposal_hash"]},
            )

            self.assertEqual(200, failed_status)
            self.assertEqual("blocked", failed_payload["goal"]["phase"])
            self.assertEqual("worker_step_failed", failed_payload["goal"]["blocked_reason"])
            self.assertEqual(proposal["step_id"], failed_payload["goal"]["approved_step_id"])

            _, failed_events = self._request("GET", f"/api/goals/{goal['goal_id']}/events?cursor=0")
            failed_event_types = [event["event_type"] for event in failed_events["events"]]
            self.assertEqual(0, failed_event_types.count("step_started"))
            self.assertEqual(0, failed_event_types.count("step_result_card"))
            self.assertEqual(1, failed_event_types.count("worker_step_failed"))

            FakeWorkerHandler.payload = {
                "status": "ok",
                "command": "analyze_data",
                "public_output_type": "DataAnalysisCard",
                "public_card": {
                    "card_id": "dataset-preflight",
                    "title": "Dataset preflight",
                    "analysis_type": "dataset_preflight",
                    "status": "ok",
                    "summary": "Dataset preflight passed aggregate checks after PC2 retry.",
                    "metrics": {"n_rows": 20},
                    "tables": [],
                    "caveats": [],
                    "suppression_applied": False,
                },
            }
            resume_status, resume_payload = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/resume",
                {"target_phase": "running", "reason": "operator fixed PC2 registered dataset mapping"},
            )
            self.assertEqual(200, resume_status)
            self.assertEqual("running", resume_payload["goal"]["phase"])

            retry_status, retry_payload = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/run-approved-step",
                {"step_id": proposal["step_id"], "proposal_hash": proposal["proposal_hash"]},
            )

            self.assertEqual(200, retry_status)
            self.assertEqual("reviewing", retry_payload["goal"]["phase"])

            _, retry_events = self._request("GET", f"/api/goals/{goal['goal_id']}/events?cursor=0")
            retry_event_types = [event["event_type"] for event in retry_events["events"]]
            self.assertEqual(1, retry_event_types.count("worker_step_failed"))
            self.assertEqual(1, retry_event_types.count("step_started"))
            self.assertEqual(1, retry_event_types.count("step_result_card"))
            self.assertNotIn("P12345", str(retry_events))
            self.assertNotIn("/data/", str(retry_events))
        finally:
            FakeWorkerHandler.payload = old_payload
            worker.shutdown()
            worker.server_close()
            worker_thread.join(timeout=5)
            if old_worker_url is None:
                os.environ.pop("PI_WORKER_URL", None)
            else:
                os.environ["PI_WORKER_URL"] = old_worker_url
            if old_worker_token is None:
                os.environ.pop("PI_AGENT_WORKER_TOKEN", None)
            else:
                os.environ["PI_AGENT_WORKER_TOKEN"] = old_worker_token

    def test_deterministic_command_waiting_for_llm_is_protocol_error(self) -> None:
        old_payload = FakeWorkerHandler.payload
        FakeWorkerHandler.payload = {
            "status": "waiting_for_llm",
            "command": "analyze_data",
            "error": "llama_cpp_unavailable",
        }
        worker, worker_thread, worker_url = self._start_fake_worker()
        old_worker_url = os.environ.get("PI_WORKER_URL")
        old_worker_token = os.environ.get("PI_AGENT_WORKER_TOKEN")
        os.environ["PI_WORKER_URL"] = worker_url
        os.environ["PI_AGENT_WORKER_TOKEN"] = "worker-token"
        try:
            goal = self._create_goal()
            proposal = self._propose_step(goal["goal_id"])
            ok_status, _ = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/approve-proposal",
                {"step_id": proposal["step_id"], "proposal_hash": proposal["proposal_hash"]},
            )
            self.assertEqual(200, ok_status)

            run_status, run_payload = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/run-approved-step",
                {"step_id": proposal["step_id"], "proposal_hash": proposal["proposal_hash"]},
            )

            self.assertEqual(502, run_status)
            self.assertEqual("blocked", run_payload["goal"]["phase"])
            self.assertEqual("worker_protocol_error", run_payload["goal"]["blocked_reason"])
            self.assertEqual("worker_protocol_error", run_payload["error"])
            self.assertEqual(proposal["step_id"], run_payload["goal"]["approved_step_id"])

            _, events_payload = self._request("GET", f"/api/goals/{goal['goal_id']}/events?cursor=0")
            event_types = [event["event_type"] for event in events_payload["events"]]
            self.assertIn("worker_protocol_error", event_types)
            self.assertNotIn("llm_unavailable", event_types)
            self.assertNotIn("step_started", event_types)
            self.assertNotIn("step_result_card", event_types)
            self.assertNotIn("llama_cpp_unavailable", str(events_payload))
            self.assertNotIn("P12345", str(events_payload))
            self.assertNotIn("/data/", str(events_payload))
        finally:
            FakeWorkerHandler.payload = old_payload
            worker.shutdown()
            worker.server_close()
            worker_thread.join(timeout=5)
            if old_worker_url is None:
                os.environ.pop("PI_WORKER_URL", None)
            else:
                os.environ["PI_WORKER_URL"] = old_worker_url
            if old_worker_token is None:
                os.environ.pop("PI_AGENT_WORKER_TOKEN", None)
            else:
                os.environ["PI_AGENT_WORKER_TOKEN"] = old_worker_token

    def test_worker_result_command_mismatch_is_protocol_error(self) -> None:
        old_payload = FakeWorkerHandler.payload
        FakeWorkerHandler.payload = {
            "status": "ok",
            "command": "propose_hypothesis",
            "public_output_type": "DataAnalysisCard",
            "public_card": {
                "card_id": "dataset-preflight",
                "title": "Dataset preflight",
                "analysis_type": "dataset_preflight",
                "status": "ok",
                "summary": "Dataset preflight passed aggregate checks.",
                "metrics": {"n_rows": 20},
                "tables": [],
                "caveats": [],
                "suppression_applied": False,
            },
        }
        worker, worker_thread, worker_url = self._start_fake_worker()
        old_worker_url = os.environ.get("PI_WORKER_URL")
        old_worker_token = os.environ.get("PI_AGENT_WORKER_TOKEN")
        os.environ["PI_WORKER_URL"] = worker_url
        os.environ["PI_AGENT_WORKER_TOKEN"] = "worker-token"
        try:
            goal = self._create_goal()
            proposal = self._propose_step(goal["goal_id"])
            ok_status, _ = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/approve-proposal",
                {"step_id": proposal["step_id"], "proposal_hash": proposal["proposal_hash"]},
            )
            self.assertEqual(200, ok_status)

            run_status, run_payload = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/run-approved-step",
                {"step_id": proposal["step_id"], "proposal_hash": proposal["proposal_hash"]},
            )

            self.assertEqual(502, run_status)
            self.assertEqual("blocked", run_payload["goal"]["phase"])
            self.assertEqual("worker_protocol_error", run_payload["goal"]["blocked_reason"])
            self.assertEqual("worker_protocol_error", run_payload["error"])
            self.assertEqual(proposal["step_id"], run_payload["goal"]["approved_step_id"])

            _, events_payload = self._request("GET", f"/api/goals/{goal['goal_id']}/events?cursor=0")
            event_types = [event["event_type"] for event in events_payload["events"]]
            self.assertIn("worker_protocol_error", event_types)
            self.assertNotIn("step_started", event_types)
            self.assertNotIn("step_result_card", event_types)
            self.assertNotIn("propose_hypothesis", str(events_payload))
            self.assertNotIn("P12345", str(events_payload))
            self.assertNotIn("/data/", str(events_payload))
        finally:
            FakeWorkerHandler.payload = old_payload
            worker.shutdown()
            worker.server_close()
            worker_thread.join(timeout=5)
            if old_worker_url is None:
                os.environ.pop("PI_WORKER_URL", None)
            else:
                os.environ["PI_WORKER_URL"] = old_worker_url
            if old_worker_token is None:
                os.environ.pop("PI_AGENT_WORKER_TOKEN", None)
            else:
                os.environ["PI_AGENT_WORKER_TOKEN"] = old_worker_token

    def test_worker_result_public_output_type_mismatch_is_protocol_error(self) -> None:
        old_payload = FakeWorkerHandler.payload
        FakeWorkerHandler.payload = {
            "status": "ok",
            "command": "analyze_data",
            "public_output_type": "PublicEventEnvelope",
            "public_event": {"text": "This is not a released DataAnalysisCard."},
        }
        worker, worker_thread, worker_url = self._start_fake_worker()
        old_worker_url = os.environ.get("PI_WORKER_URL")
        old_worker_token = os.environ.get("PI_AGENT_WORKER_TOKEN")
        os.environ["PI_WORKER_URL"] = worker_url
        os.environ["PI_AGENT_WORKER_TOKEN"] = "worker-token"
        try:
            goal = self._create_goal()
            proposal = self._propose_step(goal["goal_id"])
            ok_status, _ = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/approve-proposal",
                {"step_id": proposal["step_id"], "proposal_hash": proposal["proposal_hash"]},
            )
            self.assertEqual(200, ok_status)

            run_status, run_payload = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/run-approved-step",
                {"step_id": proposal["step_id"], "proposal_hash": proposal["proposal_hash"]},
            )

            self.assertEqual(502, run_status)
            self.assertEqual("blocked", run_payload["goal"]["phase"])
            self.assertEqual("worker_protocol_error", run_payload["goal"]["blocked_reason"])
            self.assertEqual("worker_protocol_error", run_payload["error"])
            self.assertEqual(proposal["step_id"], run_payload["goal"]["approved_step_id"])

            _, events_payload = self._request("GET", f"/api/goals/{goal['goal_id']}/events?cursor=0")
            event_types = [event["event_type"] for event in events_payload["events"]]
            self.assertIn("worker_protocol_error", event_types)
            self.assertNotIn("step_started", event_types)
            self.assertNotIn("step_result_card", event_types)
            self.assertNotIn("llm_public_event", event_types)
            self.assertNotIn("PublicEventEnvelope", str(events_payload))
            self.assertNotIn("P12345", str(events_payload))
            self.assertNotIn("/data/", str(events_payload))
        finally:
            FakeWorkerHandler.payload = old_payload
            worker.shutdown()
            worker.server_close()
            worker_thread.join(timeout=5)
            if old_worker_url is None:
                os.environ.pop("PI_WORKER_URL", None)
            else:
                os.environ["PI_WORKER_URL"] = old_worker_url
            if old_worker_token is None:
                os.environ.pop("PI_AGENT_WORKER_TOKEN", None)
            else:
                os.environ["PI_AGENT_WORKER_TOKEN"] = old_worker_token

    def test_run_approved_step_blocks_goal_when_worker_card_status_is_failed(self) -> None:
        old_payload = FakeWorkerHandler.payload
        FakeWorkerHandler.payload = {
            "status": "ok",
            "command": "analyze_data",
            "public_output_type": "DataAnalysisCard",
            "public_card": {
                "card_id": "dataset-preflight",
                "title": "Dataset preflight",
                "analysis_type": "dataset_preflight",
                "status": "failed",
                "summary": "Dataset preflight failed before safe analysis could complete.",
                "metrics": {},
                "tables": [],
                "caveats": ["Worker reported a failed public card."],
                "suppression_applied": False,
            },
        }
        worker, worker_thread, worker_url = self._start_fake_worker()
        old_worker_url = os.environ.get("PI_WORKER_URL")
        old_worker_token = os.environ.get("PI_AGENT_WORKER_TOKEN")
        os.environ["PI_WORKER_URL"] = worker_url
        os.environ["PI_AGENT_WORKER_TOKEN"] = "worker-token"
        try:
            goal = self._create_goal()
            proposal = self._propose_step(goal["goal_id"])
            ok_status, _ = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/approve-proposal",
                {"step_id": proposal["step_id"], "proposal_hash": proposal["proposal_hash"]},
            )
            self.assertEqual(200, ok_status)

            run_status, run_payload = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/run-approved-step",
                {"step_id": proposal["step_id"], "proposal_hash": proposal["proposal_hash"]},
            )

            self.assertEqual(200, run_status)
            self.assertEqual("blocked", run_payload["goal"]["phase"])
            self.assertEqual("worker_step_failed", run_payload["goal"]["blocked_reason"])
            self.assertEqual("ok", run_payload["worker_result"]["status"])
            self.assertEqual("failed", run_payload["worker_result"]["public_card"]["status"])

            _, events_payload = self._request("GET", f"/api/goals/{goal['goal_id']}/events?cursor=0")
            event_types = [event["event_type"] for event in events_payload["events"]]
            self.assertIn("step_result_card", event_types)
            self.assertIn("worker_step_failed", event_types)
            self.assertNotIn("reviewing", str(events_payload))
            self.assertNotIn("P12345", str(events_payload))
            self.assertNotIn("/data/", str(events_payload))
            self.assertNotIn("patient_id", str(events_payload))
        finally:
            FakeWorkerHandler.payload = old_payload
            worker.shutdown()
            worker.server_close()
            worker_thread.join(timeout=5)
            if old_worker_url is None:
                os.environ.pop("PI_WORKER_URL", None)
            else:
                os.environ["PI_WORKER_URL"] = old_worker_url
            if old_worker_token is None:
                os.environ.pop("PI_AGENT_WORKER_TOKEN", None)
            else:
                os.environ["PI_AGENT_WORKER_TOKEN"] = old_worker_token

    def test_finalize_report_rejects_blocked_goal_without_completion(self) -> None:
        old_payload = FakeWorkerHandler.payload
        FakeWorkerHandler.payload = {
            "status": "blocked",
            "command": "analyze_data",
            "public_output_type": "DataAnalysisCard",
            "public_card": {
                "card_id": "dataset-preflight",
                "title": "Dataset preflight",
                "analysis_type": "dataset_preflight",
                "status": "blocked",
                "summary": "Blocked because split leakage was detected in aggregate checks.",
                "metrics": {"n_rows": "suppressed", "overlap_patient_count": "suppressed"},
                "tables": [],
                "caveats": ["Small leakage counts are suppressed before release."],
                "suppression_applied": True,
            },
        }
        worker, worker_thread, worker_url = self._start_fake_worker()
        old_worker_url = os.environ.get("PI_WORKER_URL")
        old_worker_token = os.environ.get("PI_AGENT_WORKER_TOKEN")
        os.environ["PI_WORKER_URL"] = worker_url
        os.environ["PI_AGENT_WORKER_TOKEN"] = "worker-token"
        try:
            goal = self._create_goal()
            proposal = self._propose_step(goal["goal_id"])
            ok_status, _ = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/approve-proposal",
                {"step_id": proposal["step_id"], "proposal_hash": proposal["proposal_hash"]},
            )
            self.assertEqual(200, ok_status)
            run_status, run_payload = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/run-approved-step",
                {"step_id": proposal["step_id"], "proposal_hash": proposal["proposal_hash"]},
            )
            self.assertEqual(200, run_status)
            self.assertEqual("blocked", run_payload["goal"]["phase"])

            FakeWorkerHandler.payload = {
                "status": "ok",
                "command": "finalize_report",
                "public_output_type": "PublicReportCard",
                "public_report": {
                    "report_id": "pub-report-final",
                    "title": "Fundus final report",
                    "status": "ok",
                    "summary": "This should not be accepted while blocked.",
                    "sections": [],
                    "source_card_ids": [],
                    "charts": [],
                    "caveats": [],
                },
            }
            previous_worker_body = dict(FakeWorkerHandler.last_body)

            status, payload = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/finalize-report",
                {"title": "Fundus final report"},
            )

            self.assertEqual(409, status)
            self.assertEqual("goal_blocked", payload["error"])
            self.assertEqual("blocked", payload["goal"]["phase"])
            self.assertEqual(previous_worker_body, FakeWorkerHandler.last_body)

            _, events_payload = self._request("GET", f"/api/goals/{goal['goal_id']}/events?cursor=0")
            event_types = [event["event_type"] for event in events_payload["events"]]
            self.assertNotIn("final_report_ready", event_types)
        finally:
            FakeWorkerHandler.payload = old_payload
            worker.shutdown()
            worker.server_close()
            worker_thread.join(timeout=5)
            if old_worker_url is None:
                os.environ.pop("PI_WORKER_URL", None)
            else:
                os.environ["PI_WORKER_URL"] = old_worker_url
            if old_worker_token is None:
                os.environ.pop("PI_AGENT_WORKER_TOKEN", None)
            else:
                os.environ["PI_AGENT_WORKER_TOKEN"] = old_worker_token

    def test_finalize_report_collects_public_cards_and_records_report_event(self) -> None:
        worker, worker_thread, worker_url = self._start_fake_worker()
        old_worker_url = os.environ.get("PI_WORKER_URL")
        old_worker_token = os.environ.get("PI_AGENT_WORKER_TOKEN")
        old_payload = FakeWorkerHandler.payload
        os.environ["PI_WORKER_URL"] = worker_url
        os.environ["PI_AGENT_WORKER_TOKEN"] = "worker-token"
        try:
            goal = self._create_goal()
            proposal = self._propose_step(goal["goal_id"])
            ok_status, _ = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/approve-proposal",
                {"step_id": proposal["step_id"], "proposal_hash": proposal["proposal_hash"]},
            )
            self.assertEqual(200, ok_status)
            run_status, _ = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/run-approved-step",
                {"step_id": proposal["step_id"], "proposal_hash": proposal["proposal_hash"]},
            )
            self.assertEqual(200, run_status)
            goal_store = GoalStore(Path(self.temp_dir.name) / "goals")
            released_card_event = next(
                event
                for event in goal_store.read_events(goal["goal_id"], cursor=0)
                if event["event_type"] == "step_result_card"
                and event["public_payload"]["public_card"]["card_id"] == "data-inventory"
            )

            goal_store.append_public_event(
                goal["goal_id"],
                "llm_public_event",
                {
                    "step_id": "step-abc123def456",
                    "command": "propose_hypothesis",
                    "public_event": {"text": "Hypothesis: tune aggregate augmentation after dataset preflight."},
                    "evidence_refs": [
                        {
                            "id": "data-inventory",
                            "type": "DataAnalysisCard",
                            "summary": "Synthetic manifest summarized without row-level records.",
                            "source_event_id": released_card_event["event_id"],
                        }
                    ],
                },
            )

            FakeWorkerHandler.payload = {
                "status": "ok",
                "command": "finalize_report",
                "public_output_type": "PublicReportCard",
                "public_report": {
                    "report_id": "pub-report-final",
                    "title": "Fundus final report",
                    "status": "ok",
                    "summary": "Final public report from 1 validated analysis card.",
                    "sections": [
                        {
                            "card_id": "data-inventory",
                            "title": "Dataset inventory",
                            "analysis_type": "inventory",
                            "status": "ok",
                            "summary": "Synthetic manifest summarized without row-level records.",
                            "metrics": {"n_rows": 20},
                            "caveats": [],
                            "suppression_applied": False,
                        }
                    ],
                    "source_card_ids": ["data-inventory"],
                    "charts": [],
                    "caveats": [],
                },
            }

            status, payload = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/finalize-report",
                {"title": "Fundus final report"},
            )

            self.assertEqual(200, status)
            self.assertEqual("completed", payload["goal"]["status"])
            self.assertEqual("completed", payload["goal"]["phase"])
            self.assertEqual("finalize_report", FakeWorkerHandler.last_body["command"])
            self.assertEqual("data-inventory", FakeWorkerHandler.last_body["payload"]["cards"][0]["card_id"])
            self.assertEqual(
                "Hypothesis: tune aggregate augmentation after dataset preflight.",
                FakeWorkerHandler.last_body["payload"]["events"][0]["public_payload"]["public_event"]["text"],
            )
            self.assertEqual("PublicReportCard", payload["worker_result"]["public_output_type"])

            _, events_payload = self._request("GET", f"/api/goals/{goal['goal_id']}/events?cursor=0")
            event_types = [event["event_type"] for event in events_payload["events"]]
            self.assertIn("final_report_ready", event_types)
            self.assertNotIn(self.temp_dir.name, str(events_payload))
            self.assertNotIn("/data/", str(events_payload))
        finally:
            FakeWorkerHandler.payload = old_payload
            worker.shutdown()
            worker.server_close()
            worker_thread.join(timeout=5)
            if old_worker_url is None:
                os.environ.pop("PI_WORKER_URL", None)
            else:
                os.environ["PI_WORKER_URL"] = old_worker_url
            if old_worker_token is None:
                os.environ.pop("PI_AGENT_WORKER_TOKEN", None)
            else:
                os.environ["PI_AGENT_WORKER_TOKEN"] = old_worker_token

    def test_finalize_report_rejects_invalid_public_report_from_worker(self) -> None:
        worker, worker_thread, worker_url = self._start_fake_worker()
        old_worker_url = os.environ.get("PI_WORKER_URL")
        old_worker_token = os.environ.get("PI_AGENT_WORKER_TOKEN")
        old_payload = FakeWorkerHandler.payload
        os.environ["PI_WORKER_URL"] = worker_url
        os.environ["PI_AGENT_WORKER_TOKEN"] = "worker-token"
        try:
            goal = self._create_goal()
            proposal = self._propose_step(goal["goal_id"])
            ok_status, _ = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/approve-proposal",
                {"step_id": proposal["step_id"], "proposal_hash": proposal["proposal_hash"]},
            )
            self.assertEqual(200, ok_status)
            run_status, _ = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/run-approved-step",
                {"step_id": proposal["step_id"], "proposal_hash": proposal["proposal_hash"]},
            )
            self.assertEqual(200, run_status)

            FakeWorkerHandler.payload = {
                "status": "ok",
                "command": "finalize_report",
                "public_output_type": "PublicReportCard",
                "public_report": {
                    "report_id": "pub-report-final",
                    "title": "Bad final report",
                    "status": "ok",
                    "summary": "This malformed report must not complete the goal.",
                    "sections": [
                        {
                            "card_id": "bad-small-card",
                            "title": "Invalid section",
                            "analysis_type": "dataset_preflight",
                            "status": "ok",
                            "summary": "Small cell is exposed in a report section.",
                            "metrics": {"n_rows": 2},
                            "caveats": [],
                            "suppression_applied": False,
                        }
                    ],
                    "source_card_ids": ["bad-small-card"],
                    "charts": [],
                    "caveats": [],
                },
            }
            status, payload = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/finalize-report",
                {"title": "Bad final report"},
            )

            self.assertEqual(502, status)
            self.assertEqual("worker_protocol_error", payload["error"])
            self.assertEqual("blocked", payload["goal"]["phase"])
            self.assertNotIn("bad-small-card", str(payload))
            self.assertNotIn("n_rows", str(payload))

            _, events_payload = self._request("GET", f"/api/goals/{goal['goal_id']}/events?cursor=0")
            event_types = [event["event_type"] for event in events_payload["events"]]
            self.assertNotIn("final_report_ready", event_types)
            self.assertNotIn("bad-small-card", str(events_payload))
            self.assertNotIn("This malformed report must not complete the goal.", str(events_payload))
        finally:
            FakeWorkerHandler.payload = old_payload
            worker.shutdown()
            worker.server_close()
            worker_thread.join(timeout=5)
            if old_worker_url is None:
                os.environ.pop("PI_WORKER_URL", None)
            else:
                os.environ["PI_WORKER_URL"] = old_worker_url
            if old_worker_token is None:
                os.environ.pop("PI_AGENT_WORKER_TOKEN", None)
            else:
                os.environ["PI_AGENT_WORKER_TOKEN"] = old_worker_token

    def test_finalize_report_rejects_report_with_unreleased_source_card_id(self) -> None:
        worker, worker_thread, worker_url = self._start_fake_worker()
        old_worker_url = os.environ.get("PI_WORKER_URL")
        old_worker_token = os.environ.get("PI_AGENT_WORKER_TOKEN")
        old_payload = FakeWorkerHandler.payload
        os.environ["PI_WORKER_URL"] = worker_url
        os.environ["PI_AGENT_WORKER_TOKEN"] = "worker-token"
        try:
            goal = self._create_goal()
            proposal = self._propose_step(goal["goal_id"])
            ok_status, _ = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/approve-proposal",
                {"step_id": proposal["step_id"], "proposal_hash": proposal["proposal_hash"]},
            )
            self.assertEqual(200, ok_status)
            run_status, _ = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/run-approved-step",
                {"step_id": proposal["step_id"], "proposal_hash": proposal["proposal_hash"]},
            )
            self.assertEqual(200, run_status)

            FakeWorkerHandler.payload = {
                "status": "ok",
                "command": "finalize_report",
                "public_output_type": "PublicReportCard",
                "public_report": {
                    "report_id": "pub-report-final",
                    "title": "Fundus final report",
                    "status": "ok",
                    "summary": "Final report cites an unreleased analysis card.",
                    "sections": [],
                    "source_card_ids": ["unreleased-card"],
                    "charts": [],
                    "caveats": [],
                },
            }

            status, payload = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/finalize-report",
                {"title": "Fundus final report"},
            )

            self.assertEqual(502, status)
            self.assertEqual("worker_protocol_error", payload["error"])
            self.assertEqual("blocked", payload["goal"]["phase"])
            self.assertEqual("worker_protocol_error", payload["goal"]["blocked_reason"])

            _, events_payload = self._request("GET", f"/api/goals/{goal['goal_id']}/events?cursor=0")
            event_types = [event["event_type"] for event in events_payload["events"]]
            self.assertIn("worker_protocol_error", event_types)
            self.assertNotIn("final_report_ready", event_types)
            self.assertNotIn("unreleased-card", str(events_payload))
            self.assertNotIn("Final report cites", str(events_payload))
        finally:
            FakeWorkerHandler.payload = old_payload
            worker.shutdown()
            worker.server_close()
            worker_thread.join(timeout=5)
            if old_worker_url is None:
                os.environ.pop("PI_WORKER_URL", None)
            else:
                os.environ["PI_WORKER_URL"] = old_worker_url
            if old_worker_token is None:
                os.environ.pop("PI_AGENT_WORKER_TOKEN", None)
            else:
                os.environ["PI_AGENT_WORKER_TOKEN"] = old_worker_token

    def test_finalize_report_rejects_section_with_unreleased_card_reference(self) -> None:
        worker, worker_thread, worker_url = self._start_fake_worker()
        old_worker_url = os.environ.get("PI_WORKER_URL")
        old_worker_token = os.environ.get("PI_AGENT_WORKER_TOKEN")
        old_payload = FakeWorkerHandler.payload
        os.environ["PI_WORKER_URL"] = worker_url
        os.environ["PI_AGENT_WORKER_TOKEN"] = "worker-token"
        try:
            goal = self._create_goal()
            proposal = self._propose_step(goal["goal_id"])
            ok_status, _ = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/approve-proposal",
                {"step_id": proposal["step_id"], "proposal_hash": proposal["proposal_hash"]},
            )
            self.assertEqual(200, ok_status)
            run_status, _ = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/run-approved-step",
                {"step_id": proposal["step_id"], "proposal_hash": proposal["proposal_hash"]},
            )
            self.assertEqual(200, run_status)

            FakeWorkerHandler.payload = {
                "status": "ok",
                "command": "finalize_report",
                "public_output_type": "PublicReportCard",
                "public_report": {
                    "report_id": "pub-report-final",
                    "title": "Fundus final report",
                    "status": "ok",
                    "summary": "Final report top-level sources look correct.",
                    "sections": [
                        {
                            "card_id": "unreleased-card",
                            "title": "Unreleased section",
                            "summary": "This section cites evidence PC1 never sent.",
                            "metrics": {},
                        }
                    ],
                    "source_card_ids": ["data-inventory"],
                    "charts": [],
                    "caveats": [],
                },
            }

            status, payload = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/finalize-report",
                {"title": "Fundus final report"},
            )

            self.assertEqual(502, status)
            self.assertEqual("worker_protocol_error", payload["error"])
            self.assertEqual("blocked", payload["goal"]["phase"])
            self.assertEqual("worker_protocol_error", payload["goal"]["blocked_reason"])

            _, events_payload = self._request("GET", f"/api/goals/{goal['goal_id']}/events?cursor=0")
            event_types = [event["event_type"] for event in events_payload["events"]]
            self.assertIn("worker_protocol_error", event_types)
            self.assertNotIn("final_report_ready", event_types)
            self.assertNotIn("unreleased-card", str(events_payload))
            self.assertNotIn("This section cites", str(events_payload))
        finally:
            FakeWorkerHandler.payload = old_payload
            worker.shutdown()
            worker.server_close()
            worker_thread.join(timeout=5)
            if old_worker_url is None:
                os.environ.pop("PI_WORKER_URL", None)
            else:
                os.environ["PI_WORKER_URL"] = old_worker_url
            if old_worker_token is None:
                os.environ.pop("PI_AGENT_WORKER_TOKEN", None)
            else:
                os.environ["PI_AGENT_WORKER_TOKEN"] = old_worker_token

    def test_finalize_report_rejects_chart_with_unreleased_card_id_alias(self) -> None:
        worker, worker_thread, worker_url = self._start_fake_worker()
        old_worker_url = os.environ.get("PI_WORKER_URL")
        old_worker_token = os.environ.get("PI_AGENT_WORKER_TOKEN")
        old_payload = FakeWorkerHandler.payload
        os.environ["PI_WORKER_URL"] = worker_url
        os.environ["PI_AGENT_WORKER_TOKEN"] = "worker-token"
        try:
            goal = self._create_goal()
            proposal = self._propose_step(goal["goal_id"])
            ok_status, _ = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/approve-proposal",
                {"step_id": proposal["step_id"], "proposal_hash": proposal["proposal_hash"]},
            )
            self.assertEqual(200, ok_status)
            run_status, _ = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/run-approved-step",
                {"step_id": proposal["step_id"], "proposal_hash": proposal["proposal_hash"]},
            )
            self.assertEqual(200, run_status)

            FakeWorkerHandler.payload = {
                "status": "ok",
                "command": "finalize_report",
                "public_output_type": "PublicReportCard",
                "public_report": {
                    "report_id": "pub-report-final",
                    "title": "Fundus final report",
                    "status": "ok",
                    "summary": "Final report top-level sources look correct.",
                    "sections": [],
                    "source_card_ids": ["data-inventory"],
                    "charts": [
                        {
                            "chart_id": "chart-001",
                            "title": "Unreleased chart",
                            "card_id": "unreleased-card",
                            "rows": [{"split": "train", "n": 20}],
                        }
                    ],
                    "caveats": [],
                },
            }

            status, payload = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/finalize-report",
                {"title": "Fundus final report"},
            )

            self.assertEqual(502, status)
            self.assertEqual("worker_protocol_error", payload["error"])
            self.assertEqual("blocked", payload["goal"]["phase"])
            self.assertEqual("worker_protocol_error", payload["goal"]["blocked_reason"])

            _, events_payload = self._request("GET", f"/api/goals/{goal['goal_id']}/events?cursor=0")
            event_types = [event["event_type"] for event in events_payload["events"]]
            self.assertIn("worker_protocol_error", event_types)
            self.assertNotIn("final_report_ready", event_types)
            self.assertNotIn("unreleased-card", str(events_payload))
            self.assertNotIn("Unreleased chart", str(events_payload))
        finally:
            FakeWorkerHandler.payload = old_payload
            worker.shutdown()
            worker.server_close()
            worker_thread.join(timeout=5)
            if old_worker_url is None:
                os.environ.pop("PI_WORKER_URL", None)
            else:
                os.environ["PI_WORKER_URL"] = old_worker_url
            if old_worker_token is None:
                os.environ.pop("PI_AGENT_WORKER_TOKEN", None)
            else:
                os.environ["PI_AGENT_WORKER_TOKEN"] = old_worker_token

    def test_finalize_report_uses_latest_public_card_when_card_id_is_reused(self) -> None:
        worker, worker_thread, worker_url = self._start_fake_worker()
        old_worker_url = os.environ.get("PI_WORKER_URL")
        old_worker_token = os.environ.get("PI_AGENT_WORKER_TOKEN")
        old_payload = FakeWorkerHandler.payload
        os.environ["PI_WORKER_URL"] = worker_url
        os.environ["PI_AGENT_WORKER_TOKEN"] = "worker-token"
        try:
            goal = self._create_goal()
            proposal = self._propose_step(goal["goal_id"])
            ok_status, _ = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/approve-proposal",
                {"step_id": proposal["step_id"], "proposal_hash": proposal["proposal_hash"]},
            )
            self.assertEqual(200, ok_status)
            run_status, _ = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/run-approved-step",
                {"step_id": proposal["step_id"], "proposal_hash": proposal["proposal_hash"]},
            )
            self.assertEqual(200, run_status)

            GoalStore(Path(self.temp_dir.name) / "goals").append_public_event(
                goal["goal_id"],
                "step_result_card",
                _step_result_payload(
                    {
                        "card_id": "data-inventory",
                        "title": "Dataset inventory",
                        "analysis_type": "inventory",
                        "status": "ok",
                        "summary": "Latest synthetic manifest summary after rerun.",
                        "metrics": {"n_rows": 24},
                        "tables": [],
                        "caveats": [],
                        "suppression_applied": False,
                    }
                ),
            )

            FakeWorkerHandler.payload = {
                "status": "ok",
                "command": "finalize_report",
                "public_output_type": "PublicReportCard",
                "public_report": {
                    "report_id": "pub-report-final",
                    "title": "Fundus final report",
                    "status": "ok",
                    "summary": "Final public report from latest validated analysis card.",
                    "sections": [],
                    "source_card_ids": ["data-inventory"],
                    "charts": [],
                    "caveats": [],
                },
            }

            status, payload = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/finalize-report",
                {"title": "Fundus final report"},
            )

            self.assertEqual(200, status)
            self.assertEqual("completed", payload["goal"]["phase"])
            cards = FakeWorkerHandler.last_body["payload"]["cards"]
            self.assertEqual(1, len(cards))
            self.assertEqual("data-inventory", cards[0]["card_id"])
            self.assertEqual("Latest synthetic manifest summary after rerun.", cards[0]["summary"])
            self.assertEqual(24, cards[0]["metrics"]["n_rows"])
            self.assertNotIn("Synthetic manifest summarized without row-level records.", str(cards))
        finally:
            FakeWorkerHandler.payload = old_payload
            worker.shutdown()
            worker.server_close()
            worker_thread.join(timeout=5)
            if old_worker_url is None:
                os.environ.pop("PI_WORKER_URL", None)
            else:
                os.environ["PI_WORKER_URL"] = old_worker_url
            if old_worker_token is None:
                os.environ.pop("PI_AGENT_WORKER_TOKEN", None)
            else:
                os.environ["PI_AGENT_WORKER_TOKEN"] = old_worker_token

    def test_finalize_report_rejects_mixed_analysis_scope_before_worker_call(self) -> None:
        worker, worker_thread, worker_url = self._start_fake_worker()
        old_worker_url = os.environ.get("PI_WORKER_URL")
        old_worker_token = os.environ.get("PI_AGENT_WORKER_TOKEN")
        old_payload = FakeWorkerHandler.payload
        os.environ["PI_WORKER_URL"] = worker_url
        os.environ["PI_AGENT_WORKER_TOKEN"] = "worker-token"
        try:
            goal = self._create_goal()
            goal_store = GoalStore(Path(self.temp_dir.name) / "goals")
            goal_store.append_public_event(
                goal["goal_id"],
                "step_result_card",
                _step_result_payload(
                    {
                        "card_id": "dataset-preflight",
                        "title": "Dataset preflight",
                        "analysis_type": "dataset_preflight",
                        "analysis_scope": "dataset:fundus-v1",
                        "status": "ok",
                        "summary": "Aggregate preflight for one public-safe dataset scope.",
                        "metrics": {"n_rows": 24},
                        "tables": [],
                        "caveats": [],
                        "suppression_applied": False,
                    },
                    step_id="step-preflight-v1",
                ),
            )
            goal_store.append_public_event(
                goal["goal_id"],
                "step_result_card",
                _step_result_payload(
                    {
                        "card_id": "metric-analysis",
                        "title": "Metric analysis",
                        "analysis_type": "metric_analysis",
                        "analysis_scope": "dataset:fundus-v2",
                        "status": "ok",
                        "summary": "Aggregate metrics from a different dataset scope.",
                        "metrics": {"auc": 0.731},
                        "tables": [],
                        "caveats": [],
                        "suppression_applied": False,
                    },
                    step_id="step-metric-v2",
                ),
            )
            goal_store.update_goal(goal["goal_id"], phase="reviewing")
            FakeWorkerHandler.last_body = {}
            FakeWorkerHandler.payload = {
                "status": "ok",
                "command": "finalize_report",
                "public_output_type": "PublicReportCard",
                "public_report": {
                    "report_id": "pub-report-final",
                    "title": "Fundus final report",
                    "status": "ok",
                    "summary": "This response must not be reachable when PC1 sees mixed scopes.",
                    "sections": [],
                    "source_card_ids": ["dataset-preflight", "metric-analysis"],
                    "charts": [],
                    "caveats": [],
                },
            }

            status, payload = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/finalize-report",
                {"title": "Fundus final report"},
            )

            self.assertEqual(409, status)
            self.assertEqual("report_scope_mismatch", payload["error"])
            self.assertEqual({}, FakeWorkerHandler.last_body)

            _, events_payload = self._request("GET", f"/api/goals/{goal['goal_id']}/events?cursor=0")
            event_types = [event["event_type"] for event in events_payload["events"]]
            self.assertNotIn("final_report_ready", event_types)
            self.assertNotIn("This response must not be reachable", str(events_payload))
            self.assertNotIn("P12345", str(events_payload))
            self.assertNotIn("/data/", str(events_payload))
        finally:
            FakeWorkerHandler.payload = old_payload
            worker.shutdown()
            worker.server_close()
            worker_thread.join(timeout=5)
            if old_worker_url is None:
                os.environ.pop("PI_WORKER_URL", None)
            else:
                os.environ["PI_WORKER_URL"] = old_worker_url
            if old_worker_token is None:
                os.environ.pop("PI_AGENT_WORKER_TOKEN", None)
            else:
                os.environ["PI_AGENT_WORKER_TOKEN"] = old_worker_token

    def test_finalize_report_omits_llm_event_grounded_in_superseded_public_card(self) -> None:
        worker, worker_thread, worker_url = self._start_fake_worker()
        old_worker_url = os.environ.get("PI_WORKER_URL")
        old_worker_token = os.environ.get("PI_AGENT_WORKER_TOKEN")
        old_payload = FakeWorkerHandler.payload
        os.environ["PI_WORKER_URL"] = worker_url
        os.environ["PI_AGENT_WORKER_TOKEN"] = "worker-token"
        try:
            goal = self._create_goal()
            goal_store = GoalStore(Path(self.temp_dir.name) / "goals")
            goal_store.append_public_event(
                goal["goal_id"],
                "step_result_card",
                _step_result_payload(
                    {
                        "card_id": "dataset-preflight",
                        "title": "Dataset preflight",
                        "analysis_type": "dataset_preflight",
                        "status": "ok",
                        "summary": "Old dataset preflight from the first aggregate run.",
                        "metrics": {"n_rows": 20},
                        "tables": [],
                        "caveats": [],
                        "suppression_applied": False,
                    },
                    step_id="step-preflight-old",
                ),
            )

            FakeWorkerHandler.payload = {
                "status": "ok",
                "command": "propose_hypothesis",
                "public_output_type": "PublicEventEnvelope",
                "public_event": {"text": "Old hypothesis grounded in the first aggregate preflight."},
            }
            propose_status, propose_payload = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/messages",
                {
                    "message": "Generate a hypothesis from the released public preflight card.",
                    "command": "propose_hypothesis",
                    "command_args": {
                        "goal": "improve aggregate fundus model",
                        "evidence_bundle": {
                            "refs": [
                                {
                                    "id": "dataset-preflight",
                                    "type": "DataAnalysisCard",
                                    "summary": "Caller-authored stale evidence must be ignored.",
                                }
                            ]
                        },
                    },
                    "evidence_refs": ["dataset-preflight"],
                },
            )
            self.assertEqual(200, propose_status, msg=str(propose_payload))
            proposal = propose_payload["proposal"]
            approve_status, _ = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/approve-proposal",
                {"step_id": proposal["step_id"], "proposal_hash": proposal["proposal_hash"]},
            )
            self.assertEqual(200, approve_status)
            run_status, run_payload = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/run-approved-step",
                {"step_id": proposal["step_id"], "proposal_hash": proposal["proposal_hash"]},
            )
            self.assertEqual(200, run_status, msg=str(run_payload))
            self.assertEqual("reviewing", run_payload["goal"]["phase"])

            goal_store.append_public_event(
                goal["goal_id"],
                "step_result_card",
                _step_result_payload(
                    {
                        "card_id": "dataset-preflight",
                        "title": "Dataset preflight",
                        "analysis_type": "dataset_preflight",
                        "status": "ok",
                        "summary": "Latest dataset preflight after the rerun.",
                        "metrics": {"n_rows": 24},
                        "tables": [],
                        "caveats": [],
                        "suppression_applied": False,
                    },
                    step_id="step-preflight-latest",
                ),
            )
            FakeWorkerHandler.payload = {
                "status": "ok",
                "command": "finalize_report",
                "public_output_type": "PublicReportCard",
                "public_report": {
                    "report_id": "pub-report-final",
                    "title": "Fundus final report",
                    "status": "ok",
                    "summary": "Final public report from latest validated analysis card.",
                    "sections": [],
                    "source_card_ids": ["dataset-preflight"],
                    "charts": [],
                    "caveats": [],
                },
            }
            final_status, final_payload = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/finalize-report",
                {"title": "Fundus final report"},
            )

            self.assertEqual(200, final_status, msg=str(final_payload))
            sent_payload = FakeWorkerHandler.last_body["payload"]
            self.assertEqual("Latest dataset preflight after the rerun.", sent_payload["cards"][0]["summary"])
            self.assertNotIn("Old hypothesis grounded in the first aggregate preflight.", str(sent_payload))
            self.assertNotIn("Old dataset preflight from the first aggregate run.", str(sent_payload))
        finally:
            FakeWorkerHandler.payload = old_payload
            worker.shutdown()
            worker.server_close()
            worker_thread.join(timeout=5)
            if old_worker_url is None:
                os.environ.pop("PI_WORKER_URL", None)
            else:
                os.environ["PI_WORKER_URL"] = old_worker_url
            if old_worker_token is None:
                os.environ.pop("PI_AGENT_WORKER_TOKEN", None)
            else:
                os.environ["PI_AGENT_WORKER_TOKEN"] = old_worker_token

    def test_finalize_report_worker_protocol_mismatch_blocks_completion(self) -> None:
        worker, worker_thread, worker_url = self._start_fake_worker()
        old_worker_url = os.environ.get("PI_WORKER_URL")
        old_worker_token = os.environ.get("PI_AGENT_WORKER_TOKEN")
        old_payload = FakeWorkerHandler.payload
        os.environ["PI_WORKER_URL"] = worker_url
        os.environ["PI_AGENT_WORKER_TOKEN"] = "worker-token"
        try:
            goal = self._create_goal()
            proposal = self._propose_step(goal["goal_id"])
            ok_status, _ = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/approve-proposal",
                {"step_id": proposal["step_id"], "proposal_hash": proposal["proposal_hash"]},
            )
            self.assertEqual(200, ok_status)
            run_status, _ = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/run-approved-step",
                {"step_id": proposal["step_id"], "proposal_hash": proposal["proposal_hash"]},
            )
            self.assertEqual(200, run_status)

            FakeWorkerHandler.payload = {
                "status": "ok",
                "command": "analyze_data",
                "public_output_type": "DataAnalysisCard",
                "public_report": {
                    "report_id": "pub-report-final",
                    "title": "Fundus final report",
                    "status": "ok",
                    "summary": "Wrong worker schema must not complete the goal.",
                    "sections": [],
                    "source_card_ids": ["data-inventory"],
                    "charts": [],
                    "caveats": [],
                },
            }

            status, payload = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/finalize-report",
                {"title": "Fundus final report"},
            )

            self.assertEqual(502, status)
            self.assertEqual("worker_protocol_error", payload["error"])
            self.assertEqual("blocked", payload["goal"]["status"])
            self.assertEqual("blocked", payload["goal"]["phase"])
            self.assertEqual("worker_protocol_error", payload["goal"]["blocked_reason"])

            _, events_payload = self._request("GET", f"/api/goals/{goal['goal_id']}/events?cursor=0")
            event_types = [event["event_type"] for event in events_payload["events"]]
            self.assertIn("worker_protocol_error", event_types)
            self.assertNotIn("final_report_ready", event_types)
            self.assertNotIn("completed", str(events_payload))
            self.assertNotIn("Wrong worker schema", str(events_payload))
            self.assertNotIn("P12345", str(events_payload))
            self.assertNotIn("/data/", str(events_payload))
        finally:
            FakeWorkerHandler.payload = old_payload
            worker.shutdown()
            worker.server_close()
            worker_thread.join(timeout=5)
            if old_worker_url is None:
                os.environ.pop("PI_WORKER_URL", None)
            else:
                os.environ["PI_WORKER_URL"] = old_worker_url
            if old_worker_token is None:
                os.environ.pop("PI_AGENT_WORKER_TOKEN", None)
            else:
                os.environ["PI_AGENT_WORKER_TOKEN"] = old_worker_token

    def test_completed_goal_rejects_new_message_and_data_review_acknowledgement(self) -> None:
        worker, worker_thread, worker_url = self._start_fake_worker()
        old_worker_url = os.environ.get("PI_WORKER_URL")
        old_worker_token = os.environ.get("PI_AGENT_WORKER_TOKEN")
        old_payload = FakeWorkerHandler.payload
        os.environ["PI_WORKER_URL"] = worker_url
        os.environ["PI_AGENT_WORKER_TOKEN"] = "worker-token"
        try:
            goal = self._create_goal()
            proposal = self._propose_step(goal["goal_id"])
            approve_status, _ = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/approve-proposal",
                {"step_id": proposal["step_id"], "proposal_hash": proposal["proposal_hash"]},
            )
            self.assertEqual(200, approve_status)
            run_status, _ = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/run-approved-step",
                {"step_id": proposal["step_id"], "proposal_hash": proposal["proposal_hash"]},
            )
            self.assertEqual(200, run_status)

            FakeWorkerHandler.payload = {
                "status": "ok",
                "command": "finalize_report",
                "public_output_type": "PublicReportCard",
                "public_report": {
                    "report_id": "pub-report-final",
                    "title": "Fundus final report",
                    "status": "ok",
                    "summary": "Final public report from 1 validated analysis card.",
                    "sections": [],
                    "source_card_ids": ["data-inventory"],
                    "charts": [],
                    "caveats": [],
                },
            }
            finalize_status, finalize_payload = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/finalize-report",
                {"title": "Fundus final report"},
            )
            self.assertEqual(200, finalize_status)
            self.assertEqual("completed", finalize_payload["goal"]["phase"])

            message_status, message_payload = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/messages",
                {
                    "message": "Try to propose a new step after completion.",
                    "command": "analyze_data",
                    "command_args": {"manifest_id": "synthetic-demo"},
                    "evidence_refs": ["operator-rerun"],
                },
            )
            self.assertEqual(409, message_status)
            self.assertEqual("goal_completed", message_payload["error"])

            ack_status, ack_payload = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/acknowledge-data-review",
                {"reason": "operator reviewed aggregate caveat after completion"},
            )
            self.assertEqual(409, ack_status)
            self.assertEqual("goal_completed", ack_payload["error"])

            _, events_payload = self._request("GET", f"/api/goals/{goal['goal_id']}/events?cursor=0")
            event_types = [event["event_type"] for event in events_payload["events"]]
            self.assertEqual(1, event_types.count("final_report_ready"))
            self.assertNotIn("data_preflight_review_acknowledged", event_types)
            self.assertNotIn("P12345", str(events_payload))
            self.assertNotIn("/data/", str(events_payload))
        finally:
            FakeWorkerHandler.payload = old_payload
            worker.shutdown()
            worker.server_close()
            worker_thread.join(timeout=5)
            if old_worker_url is None:
                os.environ.pop("PI_WORKER_URL", None)
            else:
                os.environ["PI_WORKER_URL"] = old_worker_url
            if old_worker_token is None:
                os.environ.pop("PI_AGENT_WORKER_TOKEN", None)
            else:
                os.environ["PI_AGENT_WORKER_TOKEN"] = old_worker_token

    def test_finalize_report_worker_failure_blocks_goal_without_completion(self) -> None:
        worker, worker_thread, worker_url = self._start_fake_worker()
        old_worker_url = os.environ.get("PI_WORKER_URL")
        old_worker_token = os.environ.get("PI_AGENT_WORKER_TOKEN")
        old_payload = FakeWorkerHandler.payload
        os.environ["PI_WORKER_URL"] = worker_url
        os.environ["PI_AGENT_WORKER_TOKEN"] = "worker-token"
        try:
            goal = self._create_goal()
            proposal = self._propose_step(goal["goal_id"])
            ok_status, _ = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/approve-proposal",
                {"step_id": proposal["step_id"], "proposal_hash": proposal["proposal_hash"]},
            )
            self.assertEqual(200, ok_status)
            run_status, _ = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/run-approved-step",
                {"step_id": proposal["step_id"], "proposal_hash": proposal["proposal_hash"]},
            )
            self.assertEqual(200, run_status)

            FakeWorkerHandler.payload = {
                "status": "failed",
                "command": "finalize_report",
                "error": "public_payload_rejected",
            }

            status, payload = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/finalize-report",
                {"title": "Fundus final report"},
            )

            self.assertEqual(502, status)
            self.assertEqual("final_report_failed", payload["error"])
            self.assertEqual("blocked", payload["goal"]["status"])
            self.assertEqual("blocked", payload["goal"]["phase"])
            self.assertEqual("final_report_failed", payload["goal"]["blocked_reason"])

            _, events_payload = self._request("GET", f"/api/goals/{goal['goal_id']}/events?cursor=0")
            event_types = [event["event_type"] for event in events_payload["events"]]
            self.assertIn("final_report_failed", event_types)
            self.assertNotIn("final_report_ready", event_types)
            self.assertNotIn("completed", str(events_payload))
            self.assertNotIn("P12345", str(events_payload))
            self.assertNotIn("/data/", str(events_payload))
        finally:
            FakeWorkerHandler.payload = old_payload
            worker.shutdown()
            worker.server_close()
            worker_thread.join(timeout=5)
            if old_worker_url is None:
                os.environ.pop("PI_WORKER_URL", None)
            else:
                os.environ["PI_WORKER_URL"] = old_worker_url
            if old_worker_token is None:
                os.environ.pop("PI_AGENT_WORKER_TOKEN", None)
            else:
                os.environ["PI_AGENT_WORKER_TOKEN"] = old_worker_token

    def test_finalize_report_requires_at_least_one_public_card(self) -> None:
        goal = self._create_goal()

        status, payload = self._request(
            "POST",
            f"/api/goals/{goal['goal_id']}/finalize-report",
            {"title": "Empty report"},
        )

        self.assertEqual(409, status)
        self.assertEqual("no_public_cards", payload["error"])

    def test_finalize_report_rejects_waiting_approval_goal_without_completion(self) -> None:
        worker, worker_thread, worker_url = self._start_fake_worker()
        old_worker_url = os.environ.get("PI_WORKER_URL")
        old_worker_token = os.environ.get("PI_AGENT_WORKER_TOKEN")
        old_payload = FakeWorkerHandler.payload
        os.environ["PI_WORKER_URL"] = worker_url
        os.environ["PI_AGENT_WORKER_TOKEN"] = "worker-token"
        try:
            goal = self._create_goal()
            proposal = self._propose_step(goal["goal_id"])
            approve_status, _ = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/approve-proposal",
                {"step_id": proposal["step_id"], "proposal_hash": proposal["proposal_hash"]},
            )
            self.assertEqual(200, approve_status)
            run_status, _ = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/run-approved-step",
                {"step_id": proposal["step_id"], "proposal_hash": proposal["proposal_hash"]},
            )
            self.assertEqual(200, run_status)

            second_status, second_payload = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/messages",
                {
                    "message": "Queue another analysis before reporting.",
                    "command": "analyze_data",
                    "command_args": {"manifest_id": "synthetic-demo"},
                    "evidence_refs": ["operator-followup"],
                },
            )
            self.assertEqual(200, second_status)
            self.assertEqual("waiting_approval", second_payload["goal"]["phase"])

            FakeWorkerHandler.payload = {
                "status": "ok",
                "command": "finalize_report",
                "public_output_type": "PublicReportCard",
                "public_report": {
                    "report_id": "pub-report-final",
                    "title": "Fundus final report",
                    "status": "ok",
                    "summary": "This should not close a waiting approval goal.",
                    "sections": [],
                    "source_card_ids": ["data-inventory"],
                    "charts": [],
                    "caveats": [],
                },
            }
            previous_worker_body = dict(FakeWorkerHandler.last_body)

            status, payload = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/finalize-report",
                {"title": "Fundus final report"},
            )

            self.assertEqual(409, status)
            self.assertEqual("goal_not_ready_for_report", payload["error"])
            self.assertEqual("waiting_approval", payload["goal"]["phase"])
            self.assertEqual(previous_worker_body, FakeWorkerHandler.last_body)

            _, events_payload = self._request("GET", f"/api/goals/{goal['goal_id']}/events?cursor=0")
            event_types = [event["event_type"] for event in events_payload["events"]]
            self.assertNotIn("final_report_ready", event_types)
        finally:
            FakeWorkerHandler.payload = old_payload
            worker.shutdown()
            worker.server_close()
            worker_thread.join(timeout=5)
            if old_worker_url is None:
                os.environ.pop("PI_WORKER_URL", None)
            else:
                os.environ["PI_WORKER_URL"] = old_worker_url
            if old_worker_token is None:
                os.environ.pop("PI_AGENT_WORKER_TOKEN", None)
            else:
                os.environ["PI_AGENT_WORKER_TOKEN"] = old_worker_token

    def test_run_approved_step_without_approval_is_rejected(self) -> None:
        goal = self._create_goal()
        proposal = self._propose_step(goal["goal_id"])

        status, payload = self._request(
            "POST",
            f"/api/goals/{goal['goal_id']}/run-approved-step",
            {"step_id": proposal["step_id"], "proposal_hash": proposal["proposal_hash"]},
        )

        self.assertEqual(409, status)
        self.assertEqual("approval_required", payload["error"])

    def test_run_approved_step_without_worker_config_blocks_goal(self) -> None:
        old_worker_url = os.environ.get("PI_WORKER_URL")
        old_worker_token = os.environ.get("PI_AGENT_WORKER_TOKEN")
        os.environ.pop("PI_WORKER_URL", None)
        os.environ.pop("PI_AGENT_WORKER_TOKEN", None)
        try:
            goal = self._create_goal()
            proposal = self._propose_step(goal["goal_id"])
            ok_status, _ = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/approve-proposal",
                {"step_id": proposal["step_id"], "proposal_hash": proposal["proposal_hash"]},
            )
            self.assertEqual(200, ok_status)

            status, payload = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/run-approved-step",
                {"step_id": proposal["step_id"], "proposal_hash": proposal["proposal_hash"]},
            )

            self.assertEqual(503, status)
            self.assertEqual("worker_unavailable", payload["error"])
            self.assertEqual("blocked", payload["goal"]["phase"])
            _, events_payload = self._request("GET", f"/api/goals/{goal['goal_id']}/events?cursor=0")
            self.assertIn("worker_unavailable", [event["event_type"] for event in events_payload["events"]])
        finally:
            if old_worker_url is None:
                os.environ.pop("PI_WORKER_URL", None)
            else:
                os.environ["PI_WORKER_URL"] = old_worker_url
            if old_worker_token is None:
                os.environ.pop("PI_AGENT_WORKER_TOKEN", None)
            else:
                os.environ["PI_AGENT_WORKER_TOKEN"] = old_worker_token

    def test_blocked_goal_rejects_new_message_until_resume(self) -> None:
        old_worker_url = os.environ.get("PI_WORKER_URL")
        old_worker_token = os.environ.get("PI_AGENT_WORKER_TOKEN")
        os.environ.pop("PI_WORKER_URL", None)
        os.environ.pop("PI_AGENT_WORKER_TOKEN", None)
        try:
            goal = self._create_goal()
            proposal = self._propose_step(goal["goal_id"])
            ok_status, _ = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/approve-proposal",
                {"step_id": proposal["step_id"], "proposal_hash": proposal["proposal_hash"]},
            )
            self.assertEqual(200, ok_status)
            blocked_status, _ = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/run-approved-step",
                {"step_id": proposal["step_id"], "proposal_hash": proposal["proposal_hash"]},
            )
            self.assertEqual(503, blocked_status)

            status, payload = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/messages",
                {
                    "message": "Try to bypass resume with a new data step.",
                    "command": "analyze_data",
                    "command_args": {"manifest_id": "synthetic-demo"},
                    "evidence_refs": ["operator-retry"],
                },
            )

            self.assertEqual(409, status)
            self.assertEqual("goal_blocked", payload["error"])
            _, events_payload = self._request("GET", f"/api/goals/{goal['goal_id']}/events?cursor=0")
            event_types = [event["event_type"] for event in events_payload["events"]]
            self.assertEqual(1, event_types.count("step_proposed"))
        finally:
            if old_worker_url is None:
                os.environ.pop("PI_WORKER_URL", None)
            else:
                os.environ["PI_WORKER_URL"] = old_worker_url
            if old_worker_token is None:
                os.environ.pop("PI_AGENT_WORKER_TOKEN", None)
            else:
                os.environ["PI_AGENT_WORKER_TOKEN"] = old_worker_token

    def test_blocked_goal_rejects_approval_and_run_until_resume(self) -> None:
        old_worker_url = os.environ.get("PI_WORKER_URL")
        old_worker_token = os.environ.get("PI_AGENT_WORKER_TOKEN")
        os.environ.pop("PI_WORKER_URL", None)
        os.environ.pop("PI_AGENT_WORKER_TOKEN", None)
        try:
            goal = self._create_goal()
            pending = self._propose_step(goal["goal_id"])
            blocked_goal = GoalStore(Path(self.temp_dir.name) / "goals").update_goal(
                goal["goal_id"],
                status="blocked",
                phase="blocked",
                blocked_reason="worker_unavailable",
            )

            approve_status, approve_payload = self._request(
                "POST",
                f"/api/goals/{blocked_goal.goal_id}/approve-proposal",
                {"step_id": pending["step_id"], "proposal_hash": pending["proposal_hash"]},
            )

            self.assertEqual(409, approve_status)
            self.assertEqual("goal_blocked", approve_payload["error"])

            resumed = GoalStore(Path(self.temp_dir.name) / "goals").update_goal(
                goal["goal_id"],
                status="active",
                phase="waiting_approval",
                blocked_reason=None,
            )
            ok_status, _ = self._request(
                "POST",
                f"/api/goals/{resumed.goal_id}/approve-proposal",
                {"step_id": pending["step_id"], "proposal_hash": pending["proposal_hash"]},
            )
            self.assertEqual(200, ok_status)

            GoalStore(Path(self.temp_dir.name) / "goals").update_goal(
                goal["goal_id"],
                status="blocked",
                phase="blocked",
                blocked_reason="worker_unavailable",
            )
            run_status, run_payload = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/run-approved-step",
                {"step_id": pending["step_id"], "proposal_hash": pending["proposal_hash"]},
            )

            self.assertEqual(409, run_status)
            self.assertEqual("goal_blocked", run_payload["error"])

            _, events_payload = self._request("GET", f"/api/goals/{goal['goal_id']}/events?cursor=0")
            event_types = [event["event_type"] for event in events_payload["events"]]
            self.assertNotIn("step_started", event_types)
        finally:
            if old_worker_url is None:
                os.environ.pop("PI_WORKER_URL", None)
            else:
                os.environ["PI_WORKER_URL"] = old_worker_url
            if old_worker_token is None:
                os.environ.pop("PI_AGENT_WORKER_TOKEN", None)
            else:
                os.environ["PI_AGENT_WORKER_TOKEN"] = old_worker_token

    def test_completed_goal_rejects_approval_and_run_without_state_change(self) -> None:
        goal = self._create_goal()
        pending = self._propose_step(goal["goal_id"])
        store = GoalStore(Path(self.temp_dir.name) / "goals")
        store.update_goal(goal["goal_id"], status="completed", phase="completed")

        approve_status, approve_payload = self._request(
            "POST",
            f"/api/goals/{goal['goal_id']}/approve-proposal",
            {"step_id": pending["step_id"], "proposal_hash": pending["proposal_hash"]},
        )

        self.assertEqual(409, approve_status)
        self.assertEqual("goal_completed", approve_payload["error"])

        store.update_goal(goal["goal_id"], status="active", phase="waiting_approval")
        ok_status, _ = self._request(
            "POST",
            f"/api/goals/{goal['goal_id']}/approve-proposal",
            {"step_id": pending["step_id"], "proposal_hash": pending["proposal_hash"]},
        )
        self.assertEqual(200, ok_status)
        store.update_goal(goal["goal_id"], status="completed", phase="completed")

        run_status, run_payload = self._request(
            "POST",
            f"/api/goals/{goal['goal_id']}/run-approved-step",
            {"step_id": pending["step_id"], "proposal_hash": pending["proposal_hash"]},
        )

        self.assertEqual(409, run_status)
        self.assertEqual("goal_completed", run_payload["error"])
        _, events_payload = self._request("GET", f"/api/goals/{goal['goal_id']}/events?cursor=0")
        event_types = [event["event_type"] for event in events_payload["events"]]
        self.assertNotIn("step_started", event_types)

    def test_resume_blocked_goal_then_run_same_approved_step(self) -> None:
        old_worker_url = os.environ.get("PI_WORKER_URL")
        old_worker_token = os.environ.get("PI_AGENT_WORKER_TOKEN")
        os.environ.pop("PI_WORKER_URL", None)
        os.environ.pop("PI_AGENT_WORKER_TOKEN", None)
        worker = None
        worker_thread = None
        try:
            goal = self._create_goal()
            proposal = self._propose_step(goal["goal_id"])
            ok_status, _ = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/approve-proposal",
                {"step_id": proposal["step_id"], "proposal_hash": proposal["proposal_hash"]},
            )
            self.assertEqual(200, ok_status)

            blocked_status, blocked_payload = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/run-approved-step",
                {"step_id": proposal["step_id"], "proposal_hash": proposal["proposal_hash"]},
            )
            self.assertEqual(503, blocked_status)
            self.assertEqual("blocked", blocked_payload["goal"]["phase"])

            worker, worker_thread, worker_url = self._start_fake_worker()
            os.environ["PI_WORKER_URL"] = worker_url
            os.environ["PI_AGENT_WORKER_TOKEN"] = "worker-token"

            resume_status, resume_payload = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/resume",
                {"target_phase": "running", "reason": "operator restored worker connectivity"},
            )
            self.assertEqual(200, resume_status)
            self.assertEqual("running", resume_payload["goal"]["phase"])
            self.assertIsNone(resume_payload["goal"]["blocked_reason"])

            run_status, run_payload = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/run-approved-step",
                {"step_id": proposal["step_id"], "proposal_hash": proposal["proposal_hash"]},
            )
            self.assertEqual(200, run_status)
            self.assertEqual("reviewing", run_payload["goal"]["phase"])

            _, events_payload = self._request("GET", f"/api/goals/{goal['goal_id']}/events?cursor=0")
            event_types = [event["event_type"] for event in events_payload["events"]]
            self.assertIn("worker_unavailable", event_types)
            self.assertIn("goal_resumed", event_types)
            self.assertIn("step_started", event_types)
            self.assertIn("step_result_card", event_types)
            self.assertNotIn("/data/", str(events_payload))
        finally:
            if worker is not None:
                worker.shutdown()
                worker.server_close()
            if worker_thread is not None:
                worker_thread.join(timeout=5)
            if old_worker_url is None:
                os.environ.pop("PI_WORKER_URL", None)
            else:
                os.environ["PI_WORKER_URL"] = old_worker_url
            if old_worker_token is None:
                os.environ.pop("PI_AGENT_WORKER_TOKEN", None)
            else:
                os.environ["PI_AGENT_WORKER_TOKEN"] = old_worker_token

    def test_remote_worker_connection_failure_preserves_approved_step_for_retry(self) -> None:
        old_worker_url = os.environ.get("PI_WORKER_URL")
        old_worker_token = os.environ.get("PI_AGENT_WORKER_TOKEN")
        dead_worker, dead_worker_thread, dead_worker_url = self._start_fake_worker()
        dead_worker.shutdown()
        dead_worker.server_close()
        dead_worker_thread.join(timeout=5)
        worker = None
        worker_thread = None
        os.environ["PI_WORKER_URL"] = dead_worker_url
        os.environ["PI_AGENT_WORKER_TOKEN"] = "worker-token"
        try:
            goal = self._create_goal()
            proposal = self._propose_step(goal["goal_id"])
            ok_status, _ = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/approve-proposal",
                {"step_id": proposal["step_id"], "proposal_hash": proposal["proposal_hash"]},
            )
            self.assertEqual(200, ok_status)

            blocked_status, blocked_payload = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/run-approved-step",
                {"step_id": proposal["step_id"], "proposal_hash": proposal["proposal_hash"]},
            )
            self.assertEqual(503, blocked_status)
            self.assertEqual("worker_unavailable", blocked_payload["error"])
            self.assertEqual("blocked", blocked_payload["goal"]["phase"])
            self.assertEqual(proposal["step_id"], blocked_payload["goal"]["approved_step_id"])

            _, blocked_events = self._request("GET", f"/api/goals/{goal['goal_id']}/events?cursor=0")
            blocked_event_types = [event["event_type"] for event in blocked_events["events"]]
            self.assertIn("worker_unavailable", blocked_event_types)
            self.assertNotIn("step_started", blocked_event_types)

            worker, worker_thread, worker_url = self._start_fake_worker()
            os.environ["PI_WORKER_URL"] = worker_url
            resume_status, resume_payload = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/resume",
                {"target_phase": "running", "reason": "operator restarted the PC2 worker"},
            )
            self.assertEqual(200, resume_status)
            self.assertEqual("running", resume_payload["goal"]["phase"])

            run_status, run_payload = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/run-approved-step",
                {"step_id": proposal["step_id"], "proposal_hash": proposal["proposal_hash"]},
            )
            self.assertEqual(200, run_status)
            self.assertEqual("reviewing", run_payload["goal"]["phase"])
        finally:
            if worker is not None:
                worker.shutdown()
                worker.server_close()
            if worker_thread is not None:
                worker_thread.join(timeout=5)
            if old_worker_url is None:
                os.environ.pop("PI_WORKER_URL", None)
            else:
                os.environ["PI_WORKER_URL"] = old_worker_url
            if old_worker_token is None:
                os.environ.pop("PI_AGENT_WORKER_TOKEN", None)
            else:
                os.environ["PI_AGENT_WORKER_TOKEN"] = old_worker_token

    def test_resume_rejects_private_reason(self) -> None:
        goal = self._create_goal()

        status, payload = self._request(
            "POST",
            f"/api/goals/{goal['goal_id']}/resume",
            {"target_phase": "running", "reason": "fixed /data/fundus/P12345.png"},
        )

        self.assertEqual(409, status)
        self.assertEqual("goal_not_blocked", payload["error"])

    def test_resume_rejects_private_reason_for_blocked_goal(self) -> None:
        old_worker_url = os.environ.get("PI_WORKER_URL")
        old_worker_token = os.environ.get("PI_AGENT_WORKER_TOKEN")
        os.environ.pop("PI_WORKER_URL", None)
        os.environ.pop("PI_AGENT_WORKER_TOKEN", None)
        try:
            goal = self._create_goal()
            proposal = self._propose_step(goal["goal_id"])
            ok_status, _ = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/approve-proposal",
                {"step_id": proposal["step_id"], "proposal_hash": proposal["proposal_hash"]},
            )
            self.assertEqual(200, ok_status)
            blocked_status, _ = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/run-approved-step",
                {"step_id": proposal["step_id"], "proposal_hash": proposal["proposal_hash"]},
            )
            self.assertEqual(503, blocked_status)

            status, payload = self._request(
                "POST",
                f"/api/goals/{goal['goal_id']}/resume",
                {"target_phase": "running", "reason": "fixed /data/fundus/P12345.png"},
            )

            self.assertEqual(400, status)
            self.assertEqual("bad_request", payload["error"])
            _, events_payload = self._request("GET", f"/api/goals/{goal['goal_id']}/events?cursor=0")
            event_types = [event["event_type"] for event in events_payload["events"]]
            self.assertNotIn("goal_resumed", event_types)
            self.assertNotIn("P12345", str(events_payload))
            self.assertNotIn("/data/fundus", str(events_payload))
        finally:
            if old_worker_url is None:
                os.environ.pop("PI_WORKER_URL", None)
            else:
                os.environ["PI_WORKER_URL"] = old_worker_url
            if old_worker_token is None:
                os.environ.pop("PI_AGENT_WORKER_TOKEN", None)
            else:
                os.environ["PI_AGENT_WORKER_TOKEN"] = old_worker_token

    def test_goal_api_rejects_path_traversal_goal_id(self) -> None:
        status, payload = self._request("GET", "/api/goals/%2e%2e/private/events?cursor=0")

        self.assertEqual(400, status)
        self.assertEqual("invalid_goal_id", payload["error"])

    def test_web_goal_api_never_returns_local_absolute_paths(self) -> None:
        goal = self._create_goal()
        proposal = self._propose_step(goal["goal_id"])

        self.assertNotIn(self.temp_dir.name, str(goal))
        self.assertNotIn(self.temp_dir.name, str(proposal))

        status, payload = self._request("GET", f"/api/goals/{goal['goal_id']}/events?cursor=0")
        self.assertEqual(200, status)
        self.assertNotIn(self.temp_dir.name, str(payload))
        self.assertNotIn("/data/", str(payload))

    def test_token_required_mode_protects_goal_endpoints(self) -> None:
        old_token = os.environ.get("PI_AGENT_WEB_TOKEN")
        os.environ["PI_AGENT_WEB_TOKEN"] = "goal-token"
        try:
            status, payload = self._request(
                "POST",
                "/api/goals",
                {"title": "Goal", "objective": "Objective"},
            )
            self.assertEqual(401, status)
            self.assertEqual("unauthorized", payload["error"])

            status, payload = self._request(
                "POST",
                "/api/goals",
                {"title": "Goal", "objective": "Objective"},
                headers={"Authorization": "Bearer goal-token"},
            )
            self.assertEqual(201, status)
            goal_id = payload["goal"]["goal_id"]

            status, payload = self._request("GET", f"/api/goals/{goal_id}/events?cursor=0")
            self.assertEqual(401, status)
            self.assertEqual("unauthorized", payload["error"])
        finally:
            if old_token is None:
                os.environ.pop("PI_AGENT_WEB_TOKEN", None)
            else:
                os.environ["PI_AGENT_WEB_TOKEN"] = old_token


if __name__ == "__main__":
    unittest.main()
