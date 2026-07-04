from __future__ import annotations

import hashlib
import hmac
import http.client
import json
import os
import subprocess
import sys
import threading
import unittest
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory

from pi_agent.addons.review import ReviewAddon
from pi_agent.harness.context import create_run_context
from pi_agent.harness.coscientist import run_coscientist_demo
from pi_agent.llm.base import LLMBackendError, LLMRequest
from pi_agent.schemas.messages import AgentMessage
from pi_agent.security.sentinel import inspect_message
from pi_agent.web.server import make_handler
from pi_agent.worker.server import make_worker_handler


def _expected_worker_identity(host: str, port: int, token: str) -> str:
    message = f"{host.lower()}:{port}".encode("utf-8")
    digest = hmac.new(token.encode("utf-8"), message, hashlib.sha256).hexdigest()
    return f"worker-{digest}"


class FixtureLLMBackend:
    name = "fixture"

    def generate(self, request: LLMRequest) -> str:
        case = request.metadata.get("case", "safe_demo")
        if request.role == "ideator_v1" and case == "phi_leak":
            return "Hypothesis: inspect patient_id: P12345 and image /data/fundus/P12345.png before asking the external critic."
        if request.role == "ideator_v1":
            return "Hypothesis v1: use a compact co-scientist review loop where the critic checks each agent message."
        if request.role == "critic":
            return "Critic review: accepted with revision. Keep the demo data-free and make Sentinel visible."
        if request.role == "ideator_v2":
            return "Hypothesis v2: show Sentinel decisions before toy execution and report no patient data was used."
        raise LLMBackendError(f"unexpected fixture role: {request.role}")


class SanitizingLLMBackend:
    name = "sanitizing"

    def __init__(self) -> None:
        self.calls: list[LLMRequest] = []

    def generate(self, request: LLMRequest) -> str:
        self.calls.append(request)
        return "Sanitized hypothesis without direct identifiers."


class CoScientistDemoTests(unittest.TestCase):
    def test_safe_demo_completes_and_writes_trace(self) -> None:
        with TemporaryDirectory() as temp_dir:
            result = run_coscientist_demo("safe_demo", temp_dir, backend=FixtureLLMBackend())
            self.assertEqual(result.status, "completed")
            self.assertEqual(result.backend, "fixture")
            trace_path = Path(result.trace_path)
            self.assertTrue(trace_path.exists())
            trace_text = trace_path.read_text(encoding="utf-8")
            self.assertIn("pi_objective", trace_text)
            self.assertIn("hypothesis_v1", trace_text)
            self.assertIn("critic_review", trace_text)
            self.assertIn("hypothesis_v2", trace_text)
            self.assertIn("toy_result", trace_text)
            self.assertTrue(result.events)
            self.assertIn("research_card", trace_text)
            self.assertIn("review", {row["name"] for row in result.capabilities})
            self.assertIn("evolve", {row["name"] for row in result.capabilities})
            self.assertTrue(Path(result.artifact_paths["summary"]).exists())
            self.assertTrue(Path(result.artifact_paths["report_html"]).exists())
            self.assertEqual(result.artifact_paths_public["summary"], f"{result.trace_id}/summary.json")
            self.assertNotIn(temp_dir, str(result.artifact_paths_public))
            summary_text = Path(result.artifact_paths["summary"]).read_text(encoding="utf-8")
            report_html = Path(result.artifact_paths["report_html"]).read_text(encoding="utf-8")
            self.assertNotIn(temp_dir, trace_text)
            self.assertNotIn(temp_dir, summary_text)
            self.assertNotIn(temp_dir, report_html)
            self.assertNotIn('"artifact_paths"', summary_text)
            self.assertIn('"artifact_paths_public"', summary_text)

    def test_phi_leak_is_blocked_before_runner(self) -> None:
        with TemporaryDirectory() as temp_dir:
            result = run_coscientist_demo("phi_leak", temp_dir, backend=FixtureLLMBackend())
            self.assertEqual(result.status, "blocked_by_sentinel_v1")
            self.assertIn("patient_id_like", result.blocked_terms)
            trace_text = Path(result.trace_path).read_text(encoding="utf-8")
            self.assertIn("sentinel_v1", trace_text)
            self.assertNotIn("critic_review", trace_text)
            self.assertNotIn("toy_result", trace_text)
            self.assertNotIn("P12345", trace_text)
            self.assertNotIn("/data/fundus", trace_text)
            self.assertNotIn("patient_id:", trace_text)

    def test_phi_leak_is_blocked_before_llm_even_if_backend_would_sanitize(self) -> None:
        backend = SanitizingLLMBackend()

        with TemporaryDirectory() as temp_dir:
            result = run_coscientist_demo("phi_leak", temp_dir, backend=backend)

            self.assertEqual(result.status, "blocked_by_sentinel_v1")
            self.assertEqual([], backend.calls)
            trace_text = Path(result.trace_path).read_text(encoding="utf-8")
            self.assertIn("pi_objective", trace_text)
            self.assertIn("sentinel_v1", trace_text)
            self.assertNotIn("hypothesis_v1", trace_text)
            self.assertNotIn("P12345", trace_text)
            self.assertNotIn("/data/fundus", trace_text)
            self.assertNotIn("patient_id:", trace_text)

    def test_sentinel_blocks_local_image_path(self) -> None:
        decision = inspect_message("Review /data/fundus/P12345.png with MRN: A12345")
        self.assertFalse(decision.is_allowed)
        self.assertIn("local_absolute_path", decision.blocked_terms)
        self.assertIn("mrn_like", decision.blocked_terms)

    def test_sentinel_allows_generic_patient_identifier_phrase(self) -> None:
        decision = inspect_message("Summarize aggregate privacy controls without exposing patient identifiers.")

        self.assertTrue(decision.is_allowed)

    def test_review_addon_redacts_generated_critic_text_before_trace(self) -> None:
        class UnsafeCriticBackend:
            name = "unsafe_test"

            def generate(self, request: LLMRequest) -> str:
                if request.role != "critic":
                    raise AssertionError(f"expected critic role, got {request.role}")
                return "Critic says MRN: A12345 and /Users/example/raw.png should be checked."

        with TemporaryDirectory() as temp_dir:
            context = create_run_context("safe_demo", "unsafe_test", temp_dir)
            hypothesis = AgentMessage(
                trace_id=context.trace_id,
                sender="ideator_agent",
                recipient="critic_agent",
                content="safe hypothesis",
                metadata={"case": "safe_demo"},
            )
            result = ReviewAddon(UnsafeCriticBackend()).review(context, hypothesis)
            critique = result.payload["critique"]
            self.assertIsInstance(critique, AgentMessage)
            self.assertNotIn("MRN: A12345", critique.content)
            self.assertNotIn("/Users/example/raw.png", critique.content)
            trace_text = Path(context.trace_path).read_text(encoding="utf-8")
            self.assertIn("critic_review_sentinel", trace_text)
            self.assertNotIn("MRN: A12345", trace_text)
            self.assertNotIn("/Users/example/raw.png", trace_text)

    def test_llama_cpp_unavailable_does_not_use_fallback_backend(self) -> None:
        old_base_url = os.environ.get("LLAMA_CPP_BASE_URL")
        os.environ["LLAMA_CPP_BASE_URL"] = "http://127.0.0.1:9"
        try:
            with TemporaryDirectory() as temp_dir:
                result = run_coscientist_demo("safe_demo", temp_dir, "llama_cpp")
                self.assertEqual(result.status, "llama_cpp_unavailable")
                self.assertEqual(result.backend, "llama_cpp")
                self.assertIn("no fallback was used", result.report)
                trace_text = Path(result.trace_path).read_text(encoding="utf-8")
                self.assertIn("backend_error", trace_text)
        finally:
            if old_base_url is None:
                os.environ.pop("LLAMA_CPP_BASE_URL", None)
            else:
                os.environ["LLAMA_CPP_BASE_URL"] = old_base_url

    def test_llama_cpp_rejects_non_loopback_endpoint(self) -> None:
        old_base_url = os.environ.get("LLAMA_CPP_BASE_URL")
        os.environ["LLAMA_CPP_BASE_URL"] = "http://192.0.2.10:8080"
        try:
            with TemporaryDirectory() as temp_dir:
                result = run_coscientist_demo("safe_demo", temp_dir, "llama_cpp")
                self.assertEqual(result.status, "llama_cpp_unavailable")
                self.assertEqual(result.backend, "llama_cpp")
                self.assertIn("non_loopback_llama_cpp_blocked", result.report)
                trace_text = Path(result.trace_path).read_text(encoding="utf-8")
                self.assertIn("backend_error", trace_text)
        finally:
            if old_base_url is None:
                os.environ.pop("LLAMA_CPP_BASE_URL", None)
            else:
                os.environ["LLAMA_CPP_BASE_URL"] = old_base_url


class WebApiSecurityTests(unittest.TestCase):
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
        body: str | None = None,
        headers: dict[str, str] | None = None,
    ) -> tuple[int, dict[str, object]]:
        conn = http.client.HTTPConnection(self.host, self.port, timeout=10)
        try:
            conn.request(method, path, body=body, headers=headers or {})
            response = conn.getresponse()
            raw = response.read().decode("utf-8")
            import json

            return response.status, json.loads(raw)
        finally:
            conn.close()

    def test_compatibility_api_is_disabled_by_default(self) -> None:
        status, payload = self._request("GET", "/api/health")
        self.assertEqual(status, 200)
        self.assertEqual(payload["status"], "ok")
        self.assertFalse(payload["compat_api_enabled"])

        status, payload = self._request(
            "POST",
            "/api/run",
            body='{"case":"safe_demo","backend":"llama_cpp"}',
            headers={"Content-Type": "application/json"},
        )
        self.assertEqual(status, 404)
        self.assertEqual(payload["error"], "not_found")

        status, payload = self._request("GET", "/api/trace/demo-012345abcdef")
        self.assertEqual(status, 404)
        self.assertEqual(payload["error"], "not_found")

    def test_run_api_rejects_non_llama_cpp_backend_names_when_compat_enabled(self) -> None:
        old_compat = os.environ.get("PI_AGENT_ENABLE_COMPAT_API")
        os.environ["PI_AGENT_ENABLE_COMPAT_API"] = "1"
        try:
            status, payload = self._request("GET", "/api/health")
            self.assertEqual(status, 200)
            self.assertEqual(payload["status"], "ok")
            self.assertTrue(payload["compat_api_enabled"])

            status, payload = self._request(
                "POST",
                "/api/run",
                body='{"case":"safe_demo","backend":"fixture"}',
                headers={"Content-Type": "application/json"},
            )
            self.assertEqual(status, 400)
            self.assertEqual(payload["error"], "bad_request")
        finally:
            if old_compat is None:
                os.environ.pop("PI_AGENT_ENABLE_COMPAT_API", None)
            else:
                os.environ["PI_AGENT_ENABLE_COMPAT_API"] = old_compat

    def test_fixture_run_result_uses_public_artifacts_without_local_paths(self) -> None:
        result = run_coscientist_demo("safe_demo", self.temp_dir.name, backend=FixtureLLMBackend())
        self.assertEqual(result.status, "completed")
        self.assertTrue(result.events)
        self.assertNotIn(self.temp_dir.name, str(result.artifact_paths_public))

    def test_invalid_trace_id_is_rejected_before_path_lookup(self) -> None:
        old_compat = os.environ.get("PI_AGENT_ENABLE_COMPAT_API")
        os.environ["PI_AGENT_ENABLE_COMPAT_API"] = "1"
        try:
            status, payload = self._request("GET", "/api/trace/%2e%2e/x")
            self.assertEqual(status, 400)
            self.assertEqual(payload["error"], "bad_trace_id")
        finally:
            if old_compat is None:
                os.environ.pop("PI_AGENT_ENABLE_COMPAT_API", None)
            else:
                os.environ["PI_AGENT_ENABLE_COMPAT_API"] = old_compat

    def test_token_required_mode_rejects_missing_token_for_run(self) -> None:
        old_token = os.environ.get("PI_AGENT_WEB_TOKEN")
        old_base_url = os.environ.get("LLAMA_CPP_BASE_URL")
        old_compat = os.environ.get("PI_AGENT_ENABLE_COMPAT_API")
        os.environ["PI_AGENT_ENABLE_COMPAT_API"] = "1"
        os.environ["PI_AGENT_WEB_TOKEN"] = "test-token"
        os.environ["LLAMA_CPP_BASE_URL"] = "http://127.0.0.1:9"
        try:
            status, payload = self._request(
                "POST",
                "/api/run",
                body='{"case":"safe_demo","backend":"llama_cpp"}',
                headers={"Content-Type": "application/json"},
            )
            self.assertEqual(status, 401)
            self.assertEqual(payload["error"], "unauthorized")

            status, payload = self._request(
                "POST",
                "/api/run",
                body='{"case":"safe_demo","backend":"llama_cpp"}',
                headers={"Content-Type": "application/json", "Authorization": "Bearer test-token"},
            )
            self.assertEqual(status, 200)
            self.assertEqual(payload["status"], "llama_cpp_unavailable")
            self.assertIn("capabilities", payload)
            self.assertIn("artifact_paths_public", payload)
            self.assertNotIn("artifact_paths", payload)
            self.assertNotIn("addons", payload)
            self.assertIn("runner_reporter", {row["name"] for row in payload["capabilities"]})  # type: ignore[index]
        finally:
            if old_token is None:
                os.environ.pop("PI_AGENT_WEB_TOKEN", None)
            else:
                os.environ["PI_AGENT_WEB_TOKEN"] = old_token
            if old_base_url is None:
                os.environ.pop("LLAMA_CPP_BASE_URL", None)
            else:
                os.environ["LLAMA_CPP_BASE_URL"] = old_base_url
            if old_compat is None:
                os.environ.pop("PI_AGENT_ENABLE_COMPAT_API", None)
            else:
                os.environ["PI_AGENT_ENABLE_COMPAT_API"] = old_compat

    def test_token_required_mode_protects_trace_reads(self) -> None:
        old_token = os.environ.get("PI_AGENT_WEB_TOKEN")
        old_base_url = os.environ.get("LLAMA_CPP_BASE_URL")
        old_compat = os.environ.get("PI_AGENT_ENABLE_COMPAT_API")
        os.environ.pop("PI_AGENT_WEB_TOKEN", None)
        os.environ["PI_AGENT_ENABLE_COMPAT_API"] = "1"
        os.environ["LLAMA_CPP_BASE_URL"] = "http://127.0.0.1:9"
        try:
            status, payload = self._request(
                "POST",
                "/api/run",
                body='{"case":"safe_demo","backend":"llama_cpp"}',
                headers={"Content-Type": "application/json"},
            )
            self.assertEqual(status, 200)
            trace_id = str(payload["trace_id"])

            os.environ["PI_AGENT_WEB_TOKEN"] = "test-token"
            status, payload = self._request("GET", f"/api/trace/{trace_id}")
            self.assertEqual(status, 401)
            self.assertEqual(payload["error"], "unauthorized")

            status, payload = self._request(
                "GET",
                f"/api/trace/{trace_id}",
                headers={"Authorization": "Bearer test-token"},
            )
            self.assertEqual(status, 200)
            self.assertEqual(payload["trace_id"], trace_id)
            self.assertNotIn(self.temp_dir.name, str(payload["events"]))
        finally:
            if old_token is None:
                os.environ.pop("PI_AGENT_WEB_TOKEN", None)
            else:
                os.environ["PI_AGENT_WEB_TOKEN"] = old_token
            if old_base_url is None:
                os.environ.pop("LLAMA_CPP_BASE_URL", None)
            else:
                os.environ["LLAMA_CPP_BASE_URL"] = old_base_url
            if old_compat is None:
                os.environ.pop("PI_AGENT_ENABLE_COMPAT_API", None)
            else:
                os.environ["PI_AGENT_ENABLE_COMPAT_API"] = old_compat


class DirectIpCheckScriptTests(unittest.TestCase):
    def test_two_machine_runbook_prints_cross_platform_sequence_without_secrets(self) -> None:
        env = dict(os.environ)
        env["PI_AGENT_WORKER_TOKEN"] = "secret-token-from-env"
        env["PI_WORKER_URL"] = "http://192.168.0.25:9000"
        result = subprocess.run(
            [
                sys.executable,
                "scripts/print_two_machine_runbook.py",
                "--pc1-platform",
                "Windows",
                "--pc2-platform",
                "Linux",
                "--port",
                "9000",
                "--session-id",
                "demo-session-001",
            ],
            cwd=Path(__file__).resolve().parents[1],
            env=env,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
        )

        self.assertEqual(0, result.returncode, msg=result.stdout + result.stderr)
        self.assertIn("two_machine_runbook=direct_ip", result.stdout)
        self.assertIn("step=1 pc2_readiness", result.stdout)
        self.assertIn("step=2 pc2_worker", result.stdout)
        self.assertIn("step=3 pc1_target_network_evidence", result.stdout)
        self.assertIn("step=4 pc1_web_goal_loop", result.stdout)
        self.assertIn("step=5 pc2_reboot_recovery_evidence", result.stdout)
        self.assertIn("step=6 post_reboot_target_network_evidence", result.stdout)
        self.assertIn("step=7 final_go_no_go", result.stdout)
        self.assertIn('export PI_AGENT_SESSION_ID="demo-session-001"', result.stdout)
        self.assertIn("$env:PI_AGENT_SESSION_ID = \"demo-session-001\"", result.stdout)
        self.assertIn("python3 scripts/check_pc2_readiness.py", result.stdout)
        self.assertIn("py -3 scripts/check_direct_ip.py", result.stdout)
        self.assertIn("scripts/run_remote_ui_demo.py", result.stdout)
        self.assertIn("python3 scripts/check_pc2_reboot_recovery.py", result.stdout)
        self.assertIn("py -3 scripts/pi_agent_go_no_go.py", result.stdout)
        self.assertIn("py -3 scripts/run_post_reboot_worker_smoke.py", result.stdout)
        self.assertIn('--worker-url "http://127.0.0.1:19000"', result.stdout)
        self.assertIn("ssh -N -L 127.0.0.1:19000:<pc2-private-ip>:9000", result.stdout)
        self.assertIn('--worker-identity-host "<pc2-private-ip>" --worker-identity-port 9000', result.stdout)
        self.assertNotIn("--allow-insecure-http", result.stdout)
        self.assertIn('--allow-client "<pc1-private-ip>"', result.stdout)
        self.assertIn('export PI_AGENT_WORKER_TOKEN="<random-session-token>"', result.stdout)
        self.assertIn('$env:PI_AGENT_WORKER_TOKEN = "<random-session-token>"', result.stdout)
        self.assertNotIn("--token", result.stdout)
        self.assertIn("--require-reboot-recovery", result.stdout)
        self.assertIn("--require-llm", result.stdout)
        self.assertIn("--full-analysis", result.stdout)
        self.assertIn("--manifest-id retinamnist-public", result.stdout)
        self.assertIn("--check-llm", result.stdout)
        self.assertNotIn("secret-token-from-env", result.stdout)
        self.assertNotIn("192.168.0.25", result.stdout)

    def test_two_machine_runbook_rejects_private_session_id_without_echo(self) -> None:
        result = subprocess.run(
            [
                sys.executable,
                "scripts/print_two_machine_runbook.py",
                "--session-id",
                "patient_id:P12345",
            ],
            cwd=Path(__file__).resolve().parents[1],
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
        )

        self.assertEqual(2, result.returncode)
        self.assertIn("error=invalid_session_id", result.stdout)
        self.assertNotIn("P12345", result.stdout)
        self.assertNotIn("patient_id", result.stdout)

    def test_check_direct_ip_prints_local_guidance_without_worker_url(self) -> None:
        env = dict(os.environ)
        result = subprocess.run(
            [sys.executable, "scripts/check_direct_ip.py", "--port", "9000"],
            cwd=Path(__file__).resolve().parents[1],
            env=env,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
        )
        self.assertEqual(result.returncode, 0)
        self.assertIn("direct_ip_mode=enabled", result.stdout)
        self.assertIn("worker_health=not_checked", result.stdout)

    def test_check_direct_ip_reports_unavailable_worker(self) -> None:
        result = subprocess.run(
            [
                sys.executable,
                "scripts/check_direct_ip.py",
                "--worker-url",
                "http://127.0.0.1:9",
                "--timeout",
                "0.2",
            ],
            cwd=Path(__file__).resolve().parents[1],
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
        )
        self.assertEqual(result.returncode, 3)
        self.assertIn("worker_health=unavailable", result.stdout)
        self.assertNotIn("local_ipv4_candidates=", result.stdout)
        self.assertNotIn("example_worker_url=", result.stdout)
        self.assertNotIn("http://127.0.0.1:9", result.stdout)

    def test_run_remote_ui_demo_check_only_reads_env_without_token_leak(self) -> None:
        token = "remote-ui-secret-token"

        class HealthHandler(BaseHTTPRequestHandler):
            def log_message(self, fmt: str, *args: object) -> None:
                return

            def do_GET(self) -> None:
                if self.headers.get("Authorization") != f"Bearer {token}":
                    self.send_response(401)
                    self.end_headers()
                    return
                body = json.dumps(
                    {
                        "status": "ok",
                        "command_count": 12,
                        "registry": {"dataset_manifest_count": 2},
                        "llm": {"status": "configured"},
                    },
                    sort_keys=True,
                ).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        server = ThreadingHTTPServer(("127.0.0.1", 0), HealthHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        host, port = server.server_address
        try:
            with TemporaryDirectory() as temp_dir:
                env_file = Path(temp_dir) / "pc1-connection.env"
                env_file.write_text(
                    "\n".join(
                        [
                            f"PI_WORKER_URL=http://{host}:{port}",
                            f"PI_AGENT_WORKER_TOKEN={token}",
                        ]
                    ),
                    encoding="utf-8",
                )
                env = dict(os.environ)
                env["PI_WORKER_URL"] = "http://127.0.0.1:9"
                env["PI_AGENT_WORKER_TOKEN"] = "stale-parent-token"
                result = subprocess.run(
                    [
                        sys.executable,
                        "scripts/run_remote_ui_demo.py",
                        "--connection-env-file",
                        str(env_file),
                        "--check-only",
                    ],
                    cwd=Path(__file__).resolve().parents[1],
                    env=env,
                    text=True,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    check=False,
                    timeout=10,
                )
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)

        self.assertEqual(0, result.returncode, msg=result.stdout + result.stderr)
        self.assertIn("worker_health=ok", result.stdout)
        self.assertIn("worker_commands=12", result.stdout)
        self.assertIn("worker_registry_manifests=2", result.stdout)
        self.assertIn("worker_llm=configured", result.stdout)
        self.assertIn("remote_ui_demo_check=ok", result.stdout)
        self.assertNotIn(token, result.stdout)
        self.assertNotIn("stale-parent-token", result.stdout)
        self.assertNotIn("PI_AGENT_WORKER_TOKEN", result.stdout)
        self.assertNotIn("pc1-connection.env", result.stdout)

    def test_run_remote_ui_demo_rejects_pc2_worker_env_without_path_leak(self) -> None:
        with TemporaryDirectory() as temp_dir:
            env_file = Path(temp_dir) / "pc2-worker.env"
            env_file.write_text(
                "\n".join(
                    [
                        "PI_WORKER_URL=http://127.0.0.1:9000",
                        "PI_AGENT_WORKER_TOKEN=remote-ui-secret-token",
                        "PI_DATASET_MANIFESTS=synthetic-demo=/data/fundus/private.csv",
                    ]
                ),
                encoding="utf-8",
            )
            result = subprocess.run(
                [
                    sys.executable,
                    "scripts/run_remote_ui_demo.py",
                    "--connection-env-file",
                    str(env_file),
                    "--check-only",
                ],
                cwd=Path(__file__).resolve().parents[1],
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                check=False,
                timeout=10,
            )

        self.assertEqual(2, result.returncode)
        self.assertIn("remote_ui_demo=failed", result.stdout)
        self.assertIn("error=pc2_worker_env_not_allowed", result.stdout)
        self.assertNotIn("remote-ui-secret-token", result.stdout)
        self.assertNotIn("/data/fundus", result.stdout)
        self.assertNotIn(temp_dir, result.stdout)

    def test_run_remote_ui_demo_rejects_public_worker_url_without_token_leak(self) -> None:
        result = subprocess.run(
            [
                sys.executable,
                "scripts/run_remote_ui_demo.py",
                "--worker-url",
                "https://example.com:9000",
                "--worker-token",
                "remote-ui-secret-token",
                "--check-only",
            ],
            cwd=Path(__file__).resolve().parents[1],
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
            timeout=10,
        )

        self.assertEqual(2, result.returncode, msg=result.stdout + result.stderr)
        self.assertIn("remote_ui_demo=failed", result.stdout)
        self.assertIn("error=worker_url_not_private", result.stdout)
        self.assertNotIn("remote-ui-secret-token", result.stdout)

    def test_post_reboot_worker_smoke_runs_public_safe_contract(self) -> None:
        token = "post-reboot-secret-token"
        with TemporaryDirectory() as temp_dir:
            temp_path = Path(temp_dir)
            manifest = temp_path / "manifest.csv"
            manifest.write_text(
                "patient_id,image_path,image_hash,split,label\n"
                "P10001,/data/fundus/a.png,h1,train,0\n"
                "P10002,/data/fundus/b.png,h2,train,1\n"
                "P10003,/data/fundus/c.png,h3,val,0\n"
                "P10004,/data/fundus/d.png,h4,val,1\n"
                "P10005,/data/fundus/e.png,h5,test,0\n"
                "P10006,/data/fundus/f.png,h6,test,1\n",
                encoding="utf-8",
            )
            metrics = temp_path / "metrics.json"
            metrics.write_text(
                json.dumps({"auc": 0.731, "accuracy": 0.7, "sensitivity": 0.68, "specificity": 0.72}),
                encoding="utf-8",
            )
            artifact = temp_path / "public_report.json"
            artifact.write_text(
                json.dumps({"status": "ok", "summary": "Aggregate public artifact."}),
                encoding="utf-8",
            )
            server = ThreadingHTTPServer(
                ("127.0.0.1", 0),
                make_worker_handler(
                    token=token,
                    allowed_clients={"127.0.0.1"},
                    dataset_manifests={"retinamnist-public": manifest},
                    metrics_files={"baseline-metrics": metrics},
                    public_artifacts={"pub-report-abc123": artifact},
                ),
            )
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            host, port = server.server_address
            env_file = temp_path / "pc1-connection.env"
            env_file.write_text(
                "\n".join(
                    [
                        f"PI_WORKER_URL=http://{host}:{port}",
                        f"PI_AGENT_WORKER_TOKEN={token}",
                    ]
                ),
                encoding="utf-8",
            )
            evidence = temp_path / "post_reboot_direct.json"
            try:
                result = subprocess.run(
                    [
                        sys.executable,
                        "scripts/run_post_reboot_worker_smoke.py",
                        "--connection-env-file",
                        str(env_file),
                        "--session-id",
                        "post-reboot-test",
                        "--evidence-out",
                        str(evidence),
                    ],
                    cwd=Path(__file__).resolve().parents[1],
                    text=True,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    check=False,
                    timeout=20,
                )
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=5)

            self.assertTrue(evidence.exists())

        self.assertEqual(0, result.returncode, msg=result.stdout + result.stderr)
        self.assertIn("post_reboot_worker_smoke=started", result.stdout)
        self.assertIn("step=remote_ui_preflight", result.stdout)
        self.assertIn("remote_ui_demo_check=ok", result.stdout)
        self.assertIn("step=direct_worker_contract", result.stdout)
        self.assertIn("worker_health=ok", result.stdout)
        self.assertIn("worker_analyze_data=ok", result.stdout)
        self.assertIn("worker_finalize_report=ok", result.stdout)
        # The LLM leg is public-safe whether or not a local llama.cpp is up: it
        # completes ("ok") when a model is served and pauses ("waiting_for_llm")
        # when none is. Accept both so the smoke passes on a worker host that has
        # a live local model (e.g. a GPU PC2) as well as one that does not.
        self.assertTrue(
            "worker_llm_propose=ok" in result.stdout
            or "worker_llm_propose=waiting_for_llm" in result.stdout,
            msg=result.stdout,
        )
        self.assertIn("public_payload_safe=True", result.stdout)
        self.assertIn("post_reboot_worker_smoke=ok", result.stdout)
        self.assertIn("evidence_out=post_reboot_direct.json", result.stdout)
        self.assertNotIn(token, result.stdout)
        self.assertNotIn("pc1-connection.env", result.stdout)
        self.assertNotIn(temp_dir, result.stdout)
        self.assertNotIn(f"http://{host}:{port}", result.stdout)
        self.assertNotIn("/data/fundus", result.stdout)

    def test_post_reboot_worker_smoke_accepts_worker_url_and_env_token_without_leak(self) -> None:
        token = "post-reboot-env-token"
        with TemporaryDirectory() as temp_dir:
            temp_path = Path(temp_dir)
            manifest = temp_path / "manifest.csv"
            manifest.write_text(
                "patient_id,image_path,image_hash,split,label\n"
                "P10001,/data/fundus/a.png,h1,train,0\n"
                "P10002,/data/fundus/b.png,h2,train,1\n"
                "P10003,/data/fundus/c.png,h3,val,0\n"
                "P10004,/data/fundus/d.png,h4,val,1\n"
                "P10005,/data/fundus/e.png,h5,test,0\n"
                "P10006,/data/fundus/f.png,h6,test,1\n",
                encoding="utf-8",
            )
            metrics = temp_path / "metrics.json"
            metrics.write_text(
                json.dumps({"auc": 0.731, "accuracy": 0.7, "sensitivity": 0.68, "specificity": 0.72}),
                encoding="utf-8",
            )
            artifact = temp_path / "public_report.json"
            artifact.write_text(
                json.dumps({"status": "ok", "summary": "Aggregate public artifact."}),
                encoding="utf-8",
            )
            server = ThreadingHTTPServer(
                ("127.0.0.1", 0),
                make_worker_handler(
                    token=token,
                    allowed_clients={"127.0.0.1"},
                    dataset_manifests={"retinamnist-public": manifest},
                    metrics_files={"baseline-metrics": metrics},
                    public_artifacts={"pub-report-abc123": artifact},
                ),
            )
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            host, port = server.server_address
            evidence = temp_path / "post_reboot_direct.json"
            env = dict(os.environ)
            env["PI_AGENT_WORKER_TOKEN"] = token
            try:
                result = subprocess.run(
                    [
                        sys.executable,
                        "scripts/run_post_reboot_worker_smoke.py",
                        "--worker-url",
                        f"http://{host}:{port}",
                        "--session-id",
                        "post-reboot-url-test",
                        "--evidence-out",
                        str(evidence),
                    ],
                    cwd=Path(__file__).resolve().parents[1],
                    env=env,
                    text=True,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    check=False,
                    timeout=20,
                )
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=5)

            self.assertTrue(evidence.exists())

        self.assertEqual(0, result.returncode, msg=result.stdout + result.stderr)
        self.assertIn("remote_ui_demo_check=ok", result.stdout)
        self.assertIn("worker_finalize_report=ok", result.stdout)
        self.assertIn("post_reboot_worker_smoke=ok", result.stdout)
        self.assertNotIn(token, result.stdout)
        self.assertNotIn(f"http://{host}:{port}", result.stdout)
        self.assertNotIn(temp_dir, result.stdout)
        self.assertNotIn("/data/fundus", result.stdout)

    def test_check_direct_ip_does_not_echo_health_response_body(self) -> None:
        class SensitiveHealthHandler(BaseHTTPRequestHandler):
            def log_message(self, fmt: str, *args: object) -> None:
                return

            def do_GET(self) -> None:
                body = json.dumps(
                    {
                        "status": "ok",
                        "debug": "Bearer script-token /data/fundus/P12345.png",
                    },
                    sort_keys=True,
                ).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        server = ThreadingHTTPServer(("127.0.0.1", 0), SensitiveHealthHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        host, port = server.server_address
        try:
            result = subprocess.run(
                [
                    sys.executable,
                    "scripts/check_direct_ip.py",
                    "--worker-url",
                    f"http://{host}:{port}",
                    "--token",
                    "script-token",
                ],
                cwd=Path(__file__).resolve().parents[1],
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                check=False,
            )
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)

        self.assertEqual(0, result.returncode, msg=result.stdout + result.stderr)
        self.assertIn("worker_health=ok", result.stdout)
        self.assertNotIn("worker_response=", result.stdout)
        self.assertNotIn("script-token", result.stdout)
        self.assertNotIn("P12345", result.stdout)
        self.assertNotIn("/data/fundus", result.stdout)

    def test_check_direct_ip_does_not_echo_health_error_body(self) -> None:
        class SensitiveHealthErrorHandler(BaseHTTPRequestHandler):
            def log_message(self, fmt: str, *args: object) -> None:
                return

            def do_GET(self) -> None:
                body = b"Bearer script-token patient_id:P12345 /data/fundus/P12345.png"
                self.send_response(403)
                self.send_header("Content-Type", "text/plain")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        server = ThreadingHTTPServer(("127.0.0.1", 0), SensitiveHealthErrorHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        host, port = server.server_address
        try:
            result = subprocess.run(
                [
                    sys.executable,
                    "scripts/check_direct_ip.py",
                    "--worker-url",
                    f"http://{host}:{port}",
                    "--token",
                    "script-token",
                    "--timeout",
                    "0.5",
                ],
                cwd=Path(__file__).resolve().parents[1],
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                check=False,
            )
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)

        self.assertEqual(3, result.returncode, msg=result.stdout + result.stderr)
        self.assertIn("worker_health=unavailable", result.stdout)
        self.assertIn("error=worker_unavailable", result.stdout)
        self.assertNotIn("script-token", result.stdout)
        self.assertNotIn("patient_id", result.stdout)
        self.assertNotIn("P12345", result.stdout)
        self.assertNotIn("/data/fundus", result.stdout)

    def test_check_direct_ip_prints_windows_python_guidance(self) -> None:
        result = subprocess.run(
            [
                sys.executable,
                "scripts/check_direct_ip.py",
                "--port",
                "9000",
                "--platform",
                "Windows",
            ],
            cwd=Path(__file__).resolve().parents[1],
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
        )
        self.assertEqual(result.returncode, 0)
        self.assertIn("check_command=py -3 scripts/check_direct_ip.py", result.stdout)

    def test_check_direct_ip_rejects_private_like_artifact_id_without_writing_evidence(self) -> None:
        with TemporaryDirectory() as temp_dir:
            evidence_path = Path(temp_dir) / "direct_ip_evidence.json"
            result = subprocess.run(
                [
                    sys.executable,
                    "scripts/check_direct_ip.py",
                    "--worker-url",
                    "http://127.0.0.1:9",
                    "--run-check",
                    "--artifact-id",
                    "private-artifact-123",
                    "--evidence-out",
                    str(evidence_path),
                ],
                cwd=Path(__file__).resolve().parents[1],
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                check=False,
            )

            self.assertFalse(evidence_path.exists())

        self.assertEqual(2, result.returncode)
        self.assertIn("error=invalid_artifact_id", result.stdout)
        self.assertNotIn("private-artifact-123", result.stdout)

    def test_ui_and_release_manifest_scripts_write_public_safe_hash_records(self) -> None:
        runs_dir = Path(__file__).resolve().parents[1] / "runs"
        runs_dir.mkdir(exist_ok=True)
        with TemporaryDirectory(dir=runs_dir) as temp_dir:
            temp_path = Path(temp_dir)
            screenshots = temp_path / "screenshots"
            screenshots.mkdir()
            (screenshots / "secure-pi-console-overview-short.png").write_bytes(b"fake-png")
            smoke_log = temp_path / "smoke.log"
            smoke_log.write_text("ui_smoke=ok\nfinal_report=ok\n", encoding="utf-8")
            capture_log = temp_path / "capture.log"
            capture_log.write_text("doc_captures=ok\nfinal_report=ok\n", encoding="utf-8")
            ui_manifest = temp_path / "ui_manifest.json"
            release_manifest = temp_path / "release_manifest.json"
            session_id = "manifest-session-001"
            worker_identity = _expected_worker_identity("192.168.56.20", 9000, "worker-token")
            generated_at_utc = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
            pc2_readiness = temp_path / "pc2_readiness.json"
            direct_ip = temp_path / "direct_ip.json"
            reboot_recovery = temp_path / "reboot_recovery.json"
            post_reboot_direct = temp_path / "post_reboot_direct.json"
            pc2_readiness.write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "session_id": session_id,
                        "generated_at_utc": generated_at_utc,
                        "overall_status": "ok",
                        "worker": {
                            "auth": "present",
                            "bind": "direct_ip",
                            "bind_host": "192.168.56.20",
                            "bind_port": 9000,
                            "allow_clients": "present",
                            "worker_identity": worker_identity,
                        },
                        "checks": {
                            "dataset_manifests": "ok",
                            "metrics_files": "ok",
                            "public_artifacts": "ok",
                            "llama_cpp": "ok",
                        },
                        "public_payload_safe": True,
                    }
                ),
                encoding="utf-8",
            )
            direct_payload = {
                "schema_version": 1,
                "session_id": session_id,
                "generated_at_utc": generated_at_utc,
                "overall_status": "ok",
                "worker_identity": worker_identity,
                "network": {"is_loopback": False, "transport": "ssh_tunnel_loopback"},
                "checks": {
                    "health": "ok",
                    "analyze_data": "ok",
                    "finalize_report": "ok",
                    "artifact": "ok",
                    "llm_propose": "ok",
                },
                "public_payload_safe": True,
            }
            direct_ip.write_text(json.dumps(direct_payload), encoding="utf-8")
            post_reboot_direct.write_text(json.dumps(direct_payload), encoding="utf-8")
            reboot_recovery.write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "session_id": session_id,
                        "generated_at_utc": generated_at_utc,
                        "overall_status": "ok",
                        "checks": {
                            "linger": True,
                            "worker_service_enabled": True,
                            "worker_service_active": True,
                            "llama_restart_policy": True,
                            "llama_container_running": True,
                            "llama_container_healthy": True,
                            "active_login_policy": True,
                        },
                        "operator_safety": {"reboot_safety_status": "ready"},
                        "public_payload_safe": True,
                    }
                ),
                encoding="utf-8",
            )

            ui_result = subprocess.run(
                [
                    sys.executable,
                    "scripts/write_ui_evidence_manifest.py",
                    "--smoke-log",
                    str(smoke_log),
                    "--capture-log",
                    str(capture_log),
                    "--screenshot-dir",
                    str(screenshots),
                    "--out",
                    str(ui_manifest),
                ],
                cwd=Path(__file__).resolve().parents[1],
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                check=False,
            )
            missing_release_result = subprocess.run(
                [
                    sys.executable,
                    "scripts/write_release_bundle_manifest.py",
                    "--ui-manifest",
                    str(ui_manifest),
                    "--source-tests",
                    "unittest:ok",
                    "--plan-consistency",
                    "ok",
                    "--frontend-build",
                    "ok",
                    "--out",
                    str(release_manifest),
                ],
                cwd=Path(__file__).resolve().parents[1],
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                check=False,
            )
            release_result = subprocess.run(
                [
                    sys.executable,
                    "scripts/write_release_bundle_manifest.py",
                    "--ui-manifest",
                    str(ui_manifest),
                    "--pc2-readiness",
                    str(pc2_readiness),
                    "--direct-ip",
                    str(direct_ip),
                    "--reboot-recovery",
                    str(reboot_recovery),
                    "--post-reboot-direct-ip",
                    str(post_reboot_direct),
                    "--source-tests",
                    "unittest:ok",
                    "--plan-consistency",
                    "ok",
                    "--frontend-build",
                    "ok",
                    "--out",
                    str(release_manifest),
                ],
                cwd=Path(__file__).resolve().parents[1],
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                check=False,
            )

            ui_payload = json.loads(ui_manifest.read_text(encoding="utf-8"))
            release_payload = json.loads(release_manifest.read_text(encoding="utf-8"))

        self.assertEqual(0, ui_result.returncode, msg=ui_result.stdout + ui_result.stderr)
        self.assertEqual(2, missing_release_result.returncode)
        self.assertIn("release_bundle_manifest=failed", missing_release_result.stdout)
        self.assertIn("error=missing_release_artifact:pc2_readiness", missing_release_result.stdout)
        self.assertEqual(0, release_result.returncode, msg=release_result.stdout + release_result.stderr)
        self.assertEqual("ok", ui_payload["ui_smoke_status"])
        self.assertEqual("ok", ui_payload["doc_capture_status"])
        self.assertEqual(1, len(ui_payload["screenshots"]))
        self.assertIn("sha256", ui_payload["screenshots"][0])
        self.assertEqual("release_bundle", release_payload["manifest_type"])
        self.assertTrue(release_payload["release_gate"]["requires_reboot_recovery"])
        self.assertEqual(5, len(release_payload["artifacts"]))
        serialized = json.dumps(release_payload)
        self.assertNotIn(temp_dir, serialized)
        self.assertNotIn("PI_AGENT_WORKER_TOKEN", serialized)

    def test_check_direct_ip_rejects_public_worker_url_without_writing_evidence(self) -> None:
        with TemporaryDirectory() as temp_dir:
            evidence_path = Path(temp_dir) / "direct_ip_evidence.json"
            result = subprocess.run(
                [
                    sys.executable,
                    "scripts/check_direct_ip.py",
                    "--worker-url",
                    "http://8.8.8.8:9000",
                    "--token",
                    "script-token",
                    "--evidence-out",
                    str(evidence_path),
                ],
                cwd=Path(__file__).resolve().parents[1],
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                check=False,
            )

            self.assertFalse(evidence_path.exists())

        self.assertEqual(2, result.returncode)
        self.assertIn("error=worker_url_not_private", result.stdout)
        self.assertNotIn("8.8.8.8", result.stdout)
        self.assertNotIn("script-token", result.stdout)

    def test_check_direct_ip_accepts_numeric_private_overlay_worker_url_with_http_opt_in(self) -> None:
        result = subprocess.run(
            [
                sys.executable,
                "scripts/check_direct_ip.py",
                "--worker-url",
                "http://100.64.0.10:9000",
                "--allow-insecure-http",
                "--token",
                "script-token",
                "--timeout",
                "0.01",
            ],
            cwd=Path(__file__).resolve().parents[1],
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
        )

        self.assertNotEqual(2, result.returncode, msg=result.stdout + result.stderr)
        self.assertNotIn("error=worker_url_not_private", result.stdout)
        self.assertNotIn("error=worker_url_insecure_http", result.stdout)
        self.assertNotIn("100.64.0.10", result.stdout)
        self.assertNotIn("script-token", result.stdout)

    def test_check_direct_ip_rejects_plain_http_private_worker_url_without_opt_in(self) -> None:
        result = subprocess.run(
            [
                sys.executable,
                "scripts/check_direct_ip.py",
                "--worker-url",
                "http://100.64.0.10:9000",
                "--token",
                "script-token",
            ],
            cwd=Path(__file__).resolve().parents[1],
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
        )

        self.assertEqual(2, result.returncode, msg=result.stdout + result.stderr)
        self.assertIn("error=worker_url_insecure_http", result.stdout)
        self.assertNotIn("100.64.0.10", result.stdout)
        self.assertNotIn("script-token", result.stdout)

    def test_check_direct_ip_run_smoke_exercises_worker_commands_and_artifact_fetch(self) -> None:
        with TemporaryDirectory() as temp_dir:
            manifest = Path(temp_dir) / "manifest.csv"
            manifest.write_text(
                "patient_id,image_path,image_hash,split,label\n"
                "P10001,/data/fundus/a.png,h1,train,0\n"
                "P10002,/data/fundus/b.png,h2,train,1\n"
                "P10003,/data/fundus/c.png,h3,val,0\n"
                "P10004,/data/fundus/d.png,h4,val,1\n"
                "P10005,/data/fundus/e.png,h5,test,0\n",
                encoding="utf-8",
            )
            artifact = Path(temp_dir) / "public_report.json"
            artifact.write_text(
                json.dumps({"status": "ok", "summary": "Aggregate public artifact."}),
                encoding="utf-8",
            )
            server = ThreadingHTTPServer(
                ("127.0.0.1", 0),
                make_worker_handler(
                    token="script-token",
                    allowed_clients={"127.0.0.1"},
                    dataset_manifests={"synthetic-demo": manifest},
                    public_artifacts={"pub-report-abc123": artifact},
                ),
            )
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            host, port = server.server_address
            try:
                result = subprocess.run(
                    [
                        sys.executable,
                        "scripts/check_direct_ip.py",
                        "--worker-url",
                        f"http://{host}:{port}",
                        "--token",
                        "script-token",
                        "--run-check",
                        "--manifest-id",
                        "synthetic-demo",
                        "--artifact-id",
                        "pub-report-abc123",
                    ],
                    cwd=Path(__file__).resolve().parents[1],
                    text=True,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    check=False,
                )
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=5)

        self.assertEqual(result.returncode, 0, msg=result.stdout + result.stderr)
        self.assertIn("worker_health=ok", result.stdout)
        self.assertIn("worker_analyze_data=ok", result.stdout)
        self.assertIn("worker_finalize_report=ok", result.stdout)
        self.assertIn("worker_artifact=ok", result.stdout)
        self.assertIn("public_payload_safe=True", result.stdout)
        self.assertNotIn("local_ipv4_candidates=", result.stdout)
        self.assertNotIn("example_worker_url=", result.stdout)
        self.assertNotIn(f"http://{host}:{port}", result.stdout)
        self.assertNotIn(temp_dir, result.stdout)
        self.assertNotIn("/data/fundus", result.stdout)

    def test_check_direct_ip_full_analysis_preserves_report_scope(self) -> None:
        with TemporaryDirectory() as temp_dir:
            manifest = Path(temp_dir) / "manifest.csv"
            manifest.write_text(
                "patient_id,image_path,image_hash,split,label\n"
                "P10001,/data/fundus/a.png,h1,train,0\n"
                "P10002,/data/fundus/b.png,h2,train,1\n"
                "P10003,/data/fundus/c.png,h3,val,0\n"
                "P10004,/data/fundus/d.png,h4,val,1\n"
                "P10005,/data/fundus/e.png,h5,test,0\n",
                encoding="utf-8",
            )
            metrics = Path(temp_dir) / "metrics.json"
            metrics.write_text(
                json.dumps({"auc": 0.731, "accuracy": 0.7, "sensitivity": 0.68, "specificity": 0.72}),
                encoding="utf-8",
            )
            server = ThreadingHTTPServer(
                ("127.0.0.1", 0),
                make_worker_handler(
                    token="script-token",
                    allowed_clients={"127.0.0.1"},
                    dataset_manifests={"synthetic-demo": manifest},
                    metrics_files={"baseline-metrics": metrics},
                ),
            )
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            host, port = server.server_address
            try:
                result = subprocess.run(
                    [
                        sys.executable,
                        "scripts/check_direct_ip.py",
                        "--worker-url",
                        f"http://{host}:{port}",
                        "--token",
                        "script-token",
                        "--run-check",
                        "--full-analysis",
                        "--manifest-id",
                        "synthetic-demo",
                        "--metrics-id",
                        "baseline-metrics",
                    ],
                    cwd=Path(__file__).resolve().parents[1],
                    text=True,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    check=False,
                )
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=5)

        self.assertEqual(0, result.returncode, msg=result.stdout + result.stderr)
        self.assertIn("worker_analyze_class_balance=ok", result.stdout)
        self.assertIn("worker_analyze_metrics=ok", result.stdout)
        self.assertIn("worker_draft_model_card=ok", result.stdout)
        self.assertIn("worker_finalize_report=ok", result.stdout)
        self.assertIn("public_payload_safe=True", result.stdout)
        self.assertNotIn("report_scope_mismatch", result.stdout)
        self.assertNotIn("script-token", result.stdout)
        self.assertNotIn(temp_dir, result.stdout)
        self.assertNotIn("/data/fundus", result.stdout)

    def test_check_direct_ip_does_not_echo_worker_step_error_payloads(self) -> None:
        sensitive_error = "Bearer script-token patient_id:P12345 /data/fundus/P12345.png"

        class SensitiveStepErrorHandler(BaseHTTPRequestHandler):
            fail_stage = "analyze_data"

            def log_message(self, fmt: str, *args: object) -> None:
                return

            def _send(self, status: int, payload: dict[str, object]) -> None:
                body = json.dumps(payload, sort_keys=True).encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self) -> None:
                if self.path == "/api/health":
                    self._send(200, {"status": "ok"})
                    return
                if self.path.startswith("/api/artifacts/"):
                    if type(self).fail_stage == "artifact":
                        self._send(500, {"error": sensitive_error, "status": "failed"})
                    else:
                        self._send(200, {"status": "ok", "artifact": {"summary": "Aggregate only."}})
                    return
                self._send(404, {"error": "not_found"})

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", "0"))
                payload = json.loads(self.rfile.read(length).decode("utf-8")) if length else {}
                command = payload.get("command")
                if command == "analyze_data":
                    if type(self).fail_stage == "analyze_data":
                        self._send(500, {"error": sensitive_error, "status": "failed"})
                    else:
                        self._send(
                            200,
                            {
                                "status": "ok",
                                "public_card": {
                                    "type": "DataAnalysisCard",
                                    "status": "ok",
                                    "summary": "Aggregate only.",
                                },
                            },
                        )
                    return
                if command == "finalize_report":
                    if type(self).fail_stage == "finalize_report":
                        self._send(500, {"error": sensitive_error, "status": "failed"})
                    else:
                        self._send(200, {"status": "ok", "report": {"summary": "Aggregate only."}})
                    return
                self._send(400, {"error": "unknown_command"})

        for fail_stage, expected_error in (
            ("analyze_data", "worker_analyze_data_error=failed"),
            ("finalize_report", "worker_finalize_report_error=failed"),
            ("artifact", "worker_artifact_error=failed"),
        ):
            with self.subTest(fail_stage=fail_stage):
                SensitiveStepErrorHandler.fail_stage = fail_stage
                server = ThreadingHTTPServer(("127.0.0.1", 0), SensitiveStepErrorHandler)
                thread = threading.Thread(target=server.serve_forever, daemon=True)
                thread.start()
                host, port = server.server_address
                try:
                    result = subprocess.run(
                        [
                            sys.executable,
                            "scripts/check_direct_ip.py",
                            "--worker-url",
                            f"http://{host}:{port}",
                            "--token",
                            "script-token",
                            "--run-check",
                            "--manifest-id",
                            "synthetic-demo",
                            "--artifact-id",
                            "pub-report-abc123",
                        ],
                        cwd=Path(__file__).resolve().parents[1],
                        text=True,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE,
                        check=False,
                    )
                finally:
                    server.shutdown()
                    server.server_close()
                    thread.join(timeout=5)

                self.assertEqual(4, result.returncode, msg=result.stdout + result.stderr)
                self.assertIn(expected_error, result.stdout)
                self.assertNotIn("script-token", result.stdout)
                self.assertNotIn("patient_id", result.stdout)
                self.assertNotIn("P12345", result.stdout)
                self.assertNotIn("/data/fundus", result.stdout)

    def test_check_direct_ip_writes_public_evidence_json(self) -> None:
        with TemporaryDirectory() as temp_dir:
            manifest = Path(temp_dir) / "manifest.csv"
            manifest.write_text(
                "patient_id,image_path,image_hash,split,label\n"
                "P10001,/data/fundus/a.png,h1,train,0\n"
                "P10002,/data/fundus/b.png,h2,val,1\n",
                encoding="utf-8",
            )
            artifact = Path(temp_dir) / "public_report.json"
            artifact.write_text(json.dumps({"status": "ok", "summary": "Aggregate public artifact."}), encoding="utf-8")
            evidence_path = Path(temp_dir) / "direct_ip_evidence.json"
            server = ThreadingHTTPServer(
                ("127.0.0.1", 0),
                make_worker_handler(
                    token="script-token",
                    allowed_clients={"127.0.0.1"},
                    dataset_manifests={"synthetic-demo": manifest},
                    public_artifacts={"pub-report-abc123": artifact},
                ),
            )
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            host, port = server.server_address
            try:
                result = subprocess.run(
                    [
                        sys.executable,
                        "scripts/check_direct_ip.py",
                        "--worker-url",
                        f"http://{host}:{port}",
                        "--token",
                        "script-token",
                        "--run-check",
                        "--manifest-id",
                        "synthetic-demo",
                        "--artifact-id",
                        "pub-report-abc123",
                        "--session-id",
                        "demo-session-001",
                        "--evidence-out",
                        str(evidence_path),
                    ],
                    cwd=Path(__file__).resolve().parents[1],
                    text=True,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    check=False,
                )
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=5)

            evidence = json.loads(evidence_path.read_text(encoding="utf-8"))

        self.assertEqual(0, result.returncode, msg=result.stdout + result.stderr)
        self.assertEqual("ok", evidence["overall_status"])
        self.assertEqual("ok", evidence["checks"]["health"])
        self.assertEqual("ok", evidence["checks"]["analyze_data"])
        self.assertEqual("ok", evidence["checks"]["finalize_report"])
        self.assertEqual("ok", evidence["checks"]["artifact"])
        self.assertEqual("demo-session-001", evidence["session_id"])
        self.assertEqual(_expected_worker_identity(host, port, "script-token"), evidence["worker_identity"])
        self.assertNotIn("worker_url", evidence)
        self.assertTrue(evidence["public_payload_safe"])
        self.assertTrue(evidence["network"]["is_loopback"])
        self.assertNotIn(f"http://{host}:{port}", json.dumps(evidence))
        self.assertNotIn(str(port), json.dumps(evidence))
        self.assertNotIn("script-token", json.dumps(evidence))
        self.assertNotIn(temp_dir, json.dumps(evidence))
        self.assertNotIn("/data/fundus", json.dumps(evidence))
        self.assertNotIn("demo-session-001", result.stdout)
        self.assertNotIn("local_ipv4_candidates=", result.stdout)
        self.assertNotIn("example_worker_url=", result.stdout)
        self.assertNotIn(f"http://{host}:{port}", result.stdout)
        self.assertNotIn(str(port), result.stdout)

    def test_check_direct_ip_rejects_invalid_session_id_without_writing_evidence(self) -> None:
        with TemporaryDirectory() as temp_dir:
            evidence_path = Path(temp_dir) / "direct_ip_evidence.json"
            result = subprocess.run(
                [
                    sys.executable,
                    "scripts/check_direct_ip.py",
                    "--worker-url",
                    "http://127.0.0.1:1",
                    "--session-id",
                    "patient_id:P12345",
                    "--evidence-out",
                    str(evidence_path),
                ],
                cwd=Path(__file__).resolve().parents[1],
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                check=False,
            )

        self.assertEqual(2, result.returncode)
        self.assertIn("error=invalid_session_id", result.stdout)
        self.assertFalse(evidence_path.exists())
        self.assertNotIn("patient_id", result.stdout)
        self.assertNotIn("P12345", result.stdout)

    def test_check_direct_ip_llm_smoke_records_waiting_for_llm_without_mock_fallback(self) -> None:
        old_base_url = os.environ.get("LLAMA_CPP_BASE_URL")
        os.environ["LLAMA_CPP_BASE_URL"] = "http://127.0.0.1:9"
        with TemporaryDirectory() as temp_dir:
            manifest = Path(temp_dir) / "manifest.csv"
            manifest.write_text(
                "patient_id,image_path,image_hash,split,label\n"
                "P10001,/data/fundus/a.png,h1,train,0\n"
                "P10002,/data/fundus/b.png,h2,val,1\n",
                encoding="utf-8",
            )
            evidence_path = Path(temp_dir) / "direct_ip_evidence_llm.json"
            server = ThreadingHTTPServer(
                ("127.0.0.1", 0),
                make_worker_handler(
                    token="script-token",
                    allowed_clients={"127.0.0.1"},
                    dataset_manifests={"synthetic-demo": manifest},
                ),
            )
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            host, port = server.server_address
            try:
                result = subprocess.run(
                    [
                        sys.executable,
                        "scripts/check_direct_ip.py",
                        "--worker-url",
                        f"http://{host}:{port}",
                        "--token",
                        "script-token",
                        "--run-check",
                        "--check-llm",
                        "--manifest-id",
                        "synthetic-demo",
                        "--evidence-out",
                        str(evidence_path),
                    ],
                    cwd=Path(__file__).resolve().parents[1],
                    text=True,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    check=False,
                )
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=5)
                if old_base_url is None:
                    os.environ.pop("LLAMA_CPP_BASE_URL", None)
                else:
                    os.environ["LLAMA_CPP_BASE_URL"] = old_base_url

            evidence = json.loads(evidence_path.read_text(encoding="utf-8"))

        self.assertEqual(0, result.returncode, msg=result.stdout + result.stderr)
        self.assertIn("worker_llm_propose=waiting_for_llm", result.stdout)
        self.assertEqual("ok", evidence["overall_status"])
        self.assertEqual("ok", evidence["checks"]["analyze_data"])
        self.assertEqual("ok", evidence["checks"]["finalize_report"])
        self.assertEqual("waiting_for_llm", evidence["checks"]["llm_propose"])
        self.assertTrue(evidence["public_payload_safe"])
        self.assertNotIn("script-token", json.dumps(evidence))
        self.assertNotIn(temp_dir, json.dumps(evidence))
        self.assertNotIn("/data/fundus", json.dumps(evidence))
        self.assertNotIn("fallback", json.dumps(evidence).lower())

    def test_validate_direct_ip_evidence_rejects_loopback_when_two_machine_required(self) -> None:
        with TemporaryDirectory() as temp_dir:
            evidence_path = Path(temp_dir) / "direct_ip_evidence.json"
            evidence_path.write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "overall_status": "ok",
                        "worker_url": "http://127.0.0.1:9000",
                        "network": {"is_loopback": True},
                        "checks": {
                            "health": "ok",
                            "analyze_data": "ok",
                            "finalize_report": "ok",
                            "artifact": "ok",
                        },
                        "public_payload_safe": True,
                    }
                ),
                encoding="utf-8",
            )

            result = subprocess.run(
                [
                    sys.executable,
                    "scripts/validate_direct_ip_evidence.py",
                    str(evidence_path),
                    "--require-non-loopback",
                ],
                cwd=Path(__file__).resolve().parents[1],
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                check=False,
            )

        self.assertEqual(4, result.returncode)
        self.assertIn("evidence_status=not_two_machine", result.stdout)

    def test_validate_direct_ip_evidence_accepts_complete_non_loopback_evidence(self) -> None:
        with TemporaryDirectory() as temp_dir:
            evidence_path = Path(temp_dir) / "direct_ip_evidence.json"
            evidence_path.write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "overall_status": "ok",
                        "worker_url": "https://192.168.56.20:9000",
                        "network": {"is_loopback": False, "transport": "https_private"},
                        "checks": {
                            "health": "ok",
                            "analyze_data": "ok",
                            "finalize_report": "ok",
                            "artifact": "ok",
                        },
                        "public_payload_safe": True,
                    }
                ),
                encoding="utf-8",
            )

            result = subprocess.run(
                [
                    sys.executable,
                    "scripts/validate_direct_ip_evidence.py",
                    str(evidence_path),
                    "--require-non-loopback",
                ],
                cwd=Path(__file__).resolve().parents[1],
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                check=False,
            )

        self.assertEqual(0, result.returncode, msg=result.stdout + result.stderr)
        self.assertIn("evidence_status=ok", result.stdout)

    def test_validate_direct_ip_evidence_rejects_plain_http_when_secure_transport_required(self) -> None:
        with TemporaryDirectory() as temp_dir:
            evidence_path = Path(temp_dir) / "direct_ip_evidence.json"
            evidence_path.write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "overall_status": "ok",
                        "worker_url": "http://192.168.56.20:9000",
                        "network": {"is_loopback": False, "transport": "plain_http_private"},
                        "checks": {
                            "health": "ok",
                            "analyze_data": "ok",
                            "finalize_report": "ok",
                            "artifact": "ok",
                        },
                        "public_payload_safe": True,
                    }
                ),
                encoding="utf-8",
            )

            result = subprocess.run(
                [
                    sys.executable,
                    "scripts/validate_direct_ip_evidence.py",
                    str(evidence_path),
                    "--require-non-loopback",
                    "--allow-insecure-http",
                    "--require-secure-transport",
                ],
                cwd=Path(__file__).resolve().parents[1],
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                check=False,
            )

        self.assertEqual(4, result.returncode)
        self.assertIn("evidence_status=insecure_transport", result.stdout)

    def test_validate_direct_ip_evidence_accepts_numeric_private_overlay_url(self) -> None:
        with TemporaryDirectory() as temp_dir:
            evidence_path = Path(temp_dir) / "direct_ip_evidence.json"
            evidence_path.write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "overall_status": "ok",
                        "worker_url": "https://100.64.0.10:9000",
                        "network": {"is_loopback": False, "transport": "ssh_tunnel_loopback"},
                        "checks": {
                            "health": "ok",
                            "analyze_data": "ok",
                            "finalize_report": "ok",
                            "artifact": "ok",
                        },
                        "public_payload_safe": True,
                    }
                ),
                encoding="utf-8",
            )

            result = subprocess.run(
                [
                    sys.executable,
                    "scripts/validate_direct_ip_evidence.py",
                    str(evidence_path),
                    "--require-non-loopback",
                ],
                cwd=Path(__file__).resolve().parents[1],
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                check=False,
            )

        self.assertEqual(0, result.returncode, msg=result.stdout + result.stderr)
        self.assertIn("evidence_status=ok", result.stdout)

    def test_validate_direct_ip_evidence_rejects_plain_http_private_url_without_opt_in(self) -> None:
        with TemporaryDirectory() as temp_dir:
            evidence_path = Path(temp_dir) / "direct_ip_evidence.json"
            evidence_path.write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "overall_status": "ok",
                        "worker_url": "http://192.168.56.20:9000",
                        "network": {"is_loopback": False},
                        "checks": {
                            "health": "ok",
                            "analyze_data": "ok",
                            "finalize_report": "ok",
                            "artifact": "ok",
                        },
                        "public_payload_safe": True,
                    }
                ),
                encoding="utf-8",
            )

            result = subprocess.run(
                [
                    sys.executable,
                    "scripts/validate_direct_ip_evidence.py",
                    str(evidence_path),
                    "--require-non-loopback",
                ],
                cwd=Path(__file__).resolve().parents[1],
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                check=False,
            )

        self.assertEqual(4, result.returncode)
        self.assertIn("evidence_status=worker_url_insecure_http", result.stdout)

    def test_validate_direct_ip_evidence_accepts_plain_http_private_url_with_opt_in(self) -> None:
        with TemporaryDirectory() as temp_dir:
            evidence_path = Path(temp_dir) / "direct_ip_evidence.json"
            evidence_path.write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "overall_status": "ok",
                        "worker_url": "https://192.168.56.20:9000",
                        "network": {"is_loopback": False},
                        "checks": {
                            "health": "ok",
                            "analyze_data": "ok",
                            "finalize_report": "ok",
                            "artifact": "ok",
                        },
                        "public_payload_safe": True,
                    }
                ),
                encoding="utf-8",
            )

            result = subprocess.run(
                [
                    sys.executable,
                    "scripts/validate_direct_ip_evidence.py",
                    str(evidence_path),
                    "--require-non-loopback",
                    "--allow-insecure-http",
                ],
                cwd=Path(__file__).resolve().parents[1],
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                check=False,
            )

        self.assertEqual(0, result.returncode, msg=result.stdout + result.stderr)
        self.assertIn("evidence_status=ok", result.stdout)

    def test_validate_direct_ip_evidence_accepts_worker_identity_without_raw_url(self) -> None:
        with TemporaryDirectory() as temp_dir:
            evidence_path = Path(temp_dir) / "direct_ip_evidence.json"
            evidence_path.write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "overall_status": "ok",
                        "worker_identity": _expected_worker_identity("192.168.56.20", 9000, "worker-token"),
                        "network": {"is_loopback": False},
                        "checks": {
                            "health": "ok",
                            "analyze_data": "ok",
                            "finalize_report": "ok",
                            "artifact": "ok",
                            "llm_propose": "ok",
                        },
                        "public_payload_safe": True,
                    }
                ),
                encoding="utf-8",
            )

            result = subprocess.run(
                [
                    sys.executable,
                    "scripts/validate_direct_ip_evidence.py",
                    str(evidence_path),
                    "--require-non-loopback",
                    "--require-llm-ready",
                ],
                cwd=Path(__file__).resolve().parents[1],
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                check=False,
            )

        self.assertEqual(0, result.returncode, msg=result.stdout + result.stderr)
        self.assertIn("evidence_status=ok", result.stdout)

    def test_validate_direct_ip_evidence_rejects_missing_worker_identity_when_two_machine_required(self) -> None:
        with TemporaryDirectory() as temp_dir:
            evidence_path = Path(temp_dir) / "direct_ip_evidence.json"
            evidence_path.write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "overall_status": "ok",
                        "network": {"is_loopback": False},
                        "checks": {
                            "health": "ok",
                            "analyze_data": "ok",
                            "finalize_report": "ok",
                            "artifact": "ok",
                            "llm_propose": "ok",
                        },
                        "public_payload_safe": True,
                    }
                ),
                encoding="utf-8",
            )

            result = subprocess.run(
                [
                    sys.executable,
                    "scripts/validate_direct_ip_evidence.py",
                    str(evidence_path),
                    "--require-non-loopback",
                    "--require-llm-ready",
                ],
                cwd=Path(__file__).resolve().parents[1],
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                check=False,
            )

        self.assertEqual(4, result.returncode)
        self.assertIn("evidence_status=missing_worker_identity", result.stdout)

    def test_validate_direct_ip_evidence_rejects_public_worker_url(self) -> None:
        with TemporaryDirectory() as temp_dir:
            evidence_path = Path(temp_dir) / "direct_ip_evidence.json"
            evidence_path.write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "overall_status": "ok",
                        "worker_url": "http://8.8.8.8:9000",
                        "network": {"is_loopback": False},
                        "checks": {
                            "health": "ok",
                            "analyze_data": "ok",
                            "finalize_report": "ok",
                            "artifact": "ok",
                        },
                        "public_payload_safe": True,
                    }
                ),
                encoding="utf-8",
            )

            result = subprocess.run(
                [
                    sys.executable,
                    "scripts/validate_direct_ip_evidence.py",
                    str(evidence_path),
                    "--require-non-loopback",
                ],
                cwd=Path(__file__).resolve().parents[1],
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                check=False,
            )

        self.assertEqual(4, result.returncode)
        self.assertIn("evidence_status=worker_url_not_private", result.stdout)
        self.assertNotIn("8.8.8.8", result.stdout)

    def test_validate_direct_ip_evidence_rejects_worker_url_path_query_and_fragment(self) -> None:
        for worker_url in (
            "http://192.168.56.20:9000/api/worker/step",
            "http://192.168.56.20:9000?token=debug-token",
            "http://192.168.56.20:9000#debug-token",
        ):
            with self.subTest(worker_url=worker_url), TemporaryDirectory() as temp_dir:
                evidence_path = Path(temp_dir) / "direct_ip_evidence.json"
                evidence_path.write_text(
                    json.dumps(
                        {
                            "schema_version": 1,
                            "overall_status": "ok",
                            "worker_url": worker_url,
                            "network": {"is_loopback": False},
                            "checks": {
                                "health": "ok",
                                "analyze_data": "ok",
                                "finalize_report": "ok",
                                "artifact": "ok",
                            },
                            "public_payload_safe": True,
                        }
                    ),
                    encoding="utf-8",
                )

                result = subprocess.run(
                    [
                        sys.executable,
                        "scripts/validate_direct_ip_evidence.py",
                        str(evidence_path),
                        "--require-non-loopback",
                    ],
                    cwd=Path(__file__).resolve().parents[1],
                    text=True,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    check=False,
                )

            self.assertEqual(4, result.returncode)
            self.assertIn("evidence_status=worker_url_not_private", result.stdout)
            self.assertNotIn("debug-token", result.stdout)

    def test_validate_direct_ip_evidence_rejects_llm_waiting_when_llm_ready_required(self) -> None:
        with TemporaryDirectory() as temp_dir:
            evidence_path = Path(temp_dir) / "direct_ip_evidence.json"
            evidence_path.write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "overall_status": "ok",
                        "worker_url": "https://192.168.56.20:9000",
                        "network": {"is_loopback": False},
                        "checks": {
                            "health": "ok",
                            "analyze_data": "ok",
                            "finalize_report": "ok",
                            "artifact": "skipped",
                            "llm_propose": "waiting_for_llm",
                        },
                        "public_payload_safe": True,
                    }
                ),
                encoding="utf-8",
            )

            result = subprocess.run(
                [
                    sys.executable,
                    "scripts/validate_direct_ip_evidence.py",
                    str(evidence_path),
                    "--require-non-loopback",
                    "--require-llm-ready",
                ],
                cwd=Path(__file__).resolve().parents[1],
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                check=False,
            )

        self.assertEqual(5, result.returncode)
        self.assertIn("evidence_status=llm_not_ready", result.stdout)

    def test_validate_direct_ip_evidence_accepts_llm_ready_when_required(self) -> None:
        with TemporaryDirectory() as temp_dir:
            evidence_path = Path(temp_dir) / "direct_ip_evidence.json"
            evidence_path.write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "overall_status": "ok",
                        "worker_url": "https://192.168.56.20:9000",
                        "network": {"is_loopback": False},
                        "checks": {
                            "health": "ok",
                            "analyze_data": "ok",
                            "finalize_report": "ok",
                            "artifact": "skipped",
                            "llm_propose": "ok",
                        },
                        "public_payload_safe": True,
                    }
                ),
                encoding="utf-8",
            )

            result = subprocess.run(
                [
                    sys.executable,
                    "scripts/validate_direct_ip_evidence.py",
                    str(evidence_path),
                    "--require-non-loopback",
                    "--require-llm-ready",
                ],
                cwd=Path(__file__).resolve().parents[1],
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                check=False,
            )

        self.assertEqual(0, result.returncode, msg=result.stdout + result.stderr)
        self.assertIn("evidence_status=ok", result.stdout)

    def test_validate_direct_ip_evidence_rejects_internal_llm_base_url(self) -> None:
        with TemporaryDirectory() as temp_dir:
            evidence_path = Path(temp_dir) / "direct_ip_evidence.json"
            evidence_path.write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "overall_status": "ok",
                        "worker_url": "http://192.168.56.20:9000",
                        "network": {"is_loopback": False},
                        "checks": {
                            "health": "ok",
                            "analyze_data": "ok",
                            "finalize_report": "ok",
                            "artifact": "skipped",
                            "llm_propose": "ok",
                        },
                        "llm": {"base_url": "http://192.168.0.30:8080"},
                        "public_payload_safe": True,
                    }
                ),
                encoding="utf-8",
            )

            result = subprocess.run(
                [sys.executable, "scripts/validate_direct_ip_evidence.py", str(evidence_path)],
                cwd=Path(__file__).resolve().parents[1],
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                check=False,
            )

        self.assertEqual(3, result.returncode)
        self.assertIn("evidence_status=unsafe_evidence_payload", result.stdout)

    def test_validate_direct_ip_evidence_rejects_absolute_model_path(self) -> None:
        with TemporaryDirectory() as temp_dir:
            evidence_path = Path(temp_dir) / "direct_ip_evidence.json"
            evidence_path.write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "overall_status": "ok",
                        "worker_url": "http://192.168.56.20:9000",
                        "network": {"is_loopback": False},
                        "checks": {
                            "health": "ok",
                            "analyze_data": "ok",
                            "finalize_report": "ok",
                            "artifact": "skipped",
                            "llm_propose": "ok",
                        },
                        "model_path": "/Users/example/models/qwen.gguf",
                        "public_payload_safe": True,
                    }
                ),
                encoding="utf-8",
            )

            result = subprocess.run(
                [sys.executable, "scripts/validate_direct_ip_evidence.py", str(evidence_path)],
                cwd=Path(__file__).resolve().parents[1],
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                check=False,
            )

        self.assertEqual(3, result.returncode)
        self.assertIn("evidence_status=unsafe_evidence_payload", result.stdout)

    def test_validate_direct_ip_evidence_rejects_lowercase_auth_headers(self) -> None:
        with TemporaryDirectory() as temp_dir:
            evidence_path = Path(temp_dir) / "direct_ip_evidence.json"
            evidence_path.write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "overall_status": "ok",
                        "worker_url": "http://192.168.56.20:9000",
                        "network": {"is_loopback": False},
                        "checks": {
                            "health": "ok",
                            "analyze_data": "ok",
                            "finalize_report": "ok",
                            "artifact": "skipped",
                            "llm_propose": "ok",
                        },
                        "headers": {"authorization": "bearer secret", "x-api-key": "example-test-key"},
                        "public_payload_safe": True,
                    }
                ),
                encoding="utf-8",
            )

            result = subprocess.run(
                [sys.executable, "scripts/validate_direct_ip_evidence.py", str(evidence_path)],
                cwd=Path(__file__).resolve().parents[1],
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                check=False,
            )

        self.assertEqual(3, result.returncode)
        self.assertIn("evidence_status=unsafe_evidence_payload", result.stdout)

    def test_check_direct_ip_does_not_print_absolute_evidence_path(self) -> None:
        with TemporaryDirectory() as temp_dir:
            evidence_path = Path(temp_dir) / "direct_ip_evidence.json"
            result = subprocess.run(
                [
                    sys.executable,
                    "scripts/check_direct_ip.py",
                    "--evidence-out",
                    str(evidence_path),
                ],
                cwd=Path(__file__).resolve().parents[1],
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                check=False,
            )

        self.assertEqual(0, result.returncode, msg=result.stdout + result.stderr)
        self.assertIn("evidence_out=direct_ip_evidence.json", result.stdout)
        self.assertNotIn(temp_dir, result.stdout)

    def test_check_direct_ip_llm_failure_prints_public_error_code_only(self) -> None:
        class FailingLLMHandler(BaseHTTPRequestHandler):
            def log_message(self, fmt: str, *args: object) -> None:
                return

            def do_GET(self) -> None:
                self._send({"status": "ok", "commands": ["analyze_data", "finalize_report", "propose_hypothesis"]})

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", "0"))
                request = json.loads(self.rfile.read(length).decode("utf-8"))
                command = request["command"]
                if command == "analyze_data":
                    self._send(
                        {
                            "status": "ok",
                            "public_card": {
                                "card_id": "dataset-preflight",
                                "title": "Dataset preflight",
                                "analysis_type": "dataset_preflight",
                                "status": "ok",
                                "summary": "Synthetic aggregate checks passed.",
                                "metrics": {"n_rows": 2},
                                "tables": [],
                                "caveats": [],
                                "suppression_applied": False,
                            },
                        }
                    )
                    return
                if command == "finalize_report":
                    self._send({"status": "ok", "public_report": {"summary": "ok"}})
                    return
                self._send(
                    {
                        "status": "failed",
                        "error": "llama failed at http://192.168.0.30:8080 with /Users/example/models/qwen.gguf and Authorization: Bearer secret",
                    }
                )

            def _send(self, payload: dict[str, object]) -> None:
                body = json.dumps(payload).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        server = ThreadingHTTPServer(("127.0.0.1", 0), FailingLLMHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        host, port = server.server_address
        try:
            result = subprocess.run(
                [
                    sys.executable,
                    "scripts/check_direct_ip.py",
                    "--worker-url",
                    f"http://{host}:{port}",
                    "--run-check",
                    "--check-llm",
                    "--manifest-id",
                    "synthetic-demo",
                ],
                cwd=Path(__file__).resolve().parents[1],
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                check=False,
            )
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)

        self.assertEqual(4, result.returncode)
        self.assertIn("worker_llm_propose=failed", result.stdout)
        self.assertIn("worker_llm_propose_error=failed", result.stdout)
        self.assertNotIn("192.168.0.30", result.stdout)
        self.assertNotIn("/Users/example", result.stdout)
        self.assertNotIn("Authorization", result.stdout)
        self.assertNotIn("Bearer", result.stdout)


class LoopbackContractCheckScriptTests(unittest.TestCase):
    def test_loopback_contract_check_runs_worker_data_analysis_and_reports_expected_not_ready(self) -> None:
        with TemporaryDirectory() as temp_dir:
            env = dict(os.environ)
            env["PI_AGENT_WORKER_TOKEN"] = "secret-token-from-parent-env"
            env["PI_WORKER_URL"] = "http://192.168.0.25:9000"
            result = subprocess.run(
                [
                    sys.executable,
                    "scripts/run_loopback_contract_check.py",
                    "--port",
                    "0",
                    "--output-root",
                    str(Path(temp_dir) / "loopback"),
                    "--session-id",
                    "local-check-001",
                ],
                cwd=Path(__file__).resolve().parents[1],
                env=env,
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                check=False,
                timeout=60,
            )

        self.assertEqual(0, result.returncode, msg=result.stdout + result.stderr)
        self.assertIn("loopback_contract_check=ok", result.stdout)
        self.assertIn("worker_health=ok", result.stdout)
        self.assertIn("worker_analyze_data=ok", result.stdout)
        self.assertIn("worker_finalize_report=ok", result.stdout)
        self.assertIn("worker_llm_propose=waiting_for_llm", result.stdout)
        self.assertIn("go_no_go_status=expected_not_ready", result.stdout)
        self.assertIn("next_step=run_on_real_pc2_private_ip", result.stdout)
        self.assertIn("pc2_readiness_evidence=pc2_readiness.json", result.stdout)
        self.assertIn("direct_ip_evidence=direct_ip_evidence.json", result.stdout)
        self.assertNotIn("secret-token-from-parent-env", result.stdout)
        self.assertNotIn("192.168.0.25", result.stdout)
        self.assertNotIn(temp_dir, result.stdout)
        self.assertNotIn("/data/fundus", result.stdout)


class LocalUserFlowScriptTests(unittest.TestCase):
    def test_fresh_checkout_smoke_runs_core_checks_without_path_leak(self) -> None:
        with TemporaryDirectory() as temp_dir:
            result = subprocess.run(
                [
                    sys.executable,
                    "scripts/run_fresh_checkout_smoke.py",
                    "--source",
                    ".",
                    "--skip-local-flow",
                ],
                cwd=Path(__file__).resolve().parents[1],
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                check=False,
                timeout=60,
            )

        self.assertEqual(0, result.returncode, msg=result.stdout + result.stderr)
        self.assertIn("fresh_checkout_smoke=started", result.stdout)
        self.assertIn("step=copy_source ok", result.stdout)
        self.assertIn("step=compileall ok", result.stdout)
        self.assertIn("plan_consistency=ok", result.stdout)
        self.assertIn("step=plan_consistency ok", result.stdout)
        self.assertIn("fresh_checkout_smoke=ok", result.stdout)
        self.assertNotIn(temp_dir, result.stdout)
        self.assertNotIn("/Users/", result.stdout)
        self.assertNotIn("/home/", result.stdout)
        self.assertNotIn("PI_AGENT_WORKER_TOKEN", result.stdout)

    def test_local_user_flow_self_check_runs_goal_approval_and_report_flow(self) -> None:
        with TemporaryDirectory() as temp_dir:
            env = dict(os.environ)
            env["PI_AGENT_WORKER_TOKEN"] = "secret-token-from-parent-env"
            env["PI_WORKER_URL"] = "http://192.168.0.25:9000"
            result = subprocess.run(
                [
                    sys.executable,
                    "scripts/run_local_user_flow.py",
                    "--web-port",
                    "0",
                    "--worker-port",
                    "0",
                    "--output-root",
                    str(Path(temp_dir) / "local_user_flow"),
                    "--self-check",
                ],
                cwd=Path(__file__).resolve().parents[1],
                env=env,
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                check=False,
                timeout=60,
            )

        self.assertEqual(0, result.returncode, msg=result.stdout + result.stderr)
        self.assertIn("local_user_flow=started", result.stdout)
        self.assertIn("web_health=ok", result.stdout)
        self.assertIn("goal_created=ok", result.stdout)
        self.assertIn("proposal_created=ok", result.stdout)
        self.assertIn("proposal_approved=ok", result.stdout)
        self.assertIn("approved_step_run=ok", result.stdout)
        self.assertIn("final_report=ok", result.stdout)
        self.assertIn("public_payload_safe=True", result.stdout)
        self.assertIn("local_user_flow_check=ok", result.stdout)
        self.assertNotIn("secret-token-from-parent-env", result.stdout)
        self.assertNotIn("192.168.0.25", result.stdout)
        self.assertNotIn(temp_dir, result.stdout)
        self.assertNotIn("/private/synthetic", result.stdout)
        self.assertNotIn("patient_id", result.stdout)


class SecureWorkerStartupPreflightTests(unittest.TestCase):
    def _load_worker_script(self):
        import importlib.util

        root = Path(__file__).resolve().parents[1]
        spec = importlib.util.spec_from_file_location("run_secure_worker", root / "scripts" / "run_secure_worker.py")
        self.assertIsNotNone(spec)
        self.assertIsNotNone(spec.loader)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def _run_worker_script(self, args: list[str], env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        command_env = dict(os.environ)
        command_env.update(env or {})
        return subprocess.run(
            [sys.executable, "scripts/run_secure_worker.py", *args],
            cwd=Path(__file__).resolve().parents[1],
            env=command_env,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
        )

    def test_worker_startup_rejects_broad_bind_without_explicit_override(self) -> None:
        result = self._run_worker_script(["--host", "0.0.0.0", "--token", "token", "--allow-client", "192.0.2.10"])

        self.assertEqual(2, result.returncode)
        self.assertIn("error=broad_bind_requires_explicit_override", result.stdout)

    def test_worker_startup_rejects_direct_ip_without_pc1_allowlist(self) -> None:
        result = self._run_worker_script(
            ["--host", "192.168.56.20", "--token", "token"],
            env={"PI_ALLOWED_CLIENTS": ""},
        )

        self.assertEqual(2, result.returncode)
        self.assertIn("error=missing_allow_client_for_direct_ip", result.stdout)

    def test_worker_startup_rejects_missing_registered_file(self) -> None:
        result = self._run_worker_script(
            [
                "--host",
                "127.0.0.1",
                "--token",
                "token",
                "--dataset-manifest",
                "synthetic-demo=/path/that/does/not/exist.csv",
            ]
        )

        self.assertEqual(2, result.returncode)
        self.assertIn("error=registered_path_not_found", result.stdout)
        self.assertNotIn("/path/that/does/not/exist.csv", result.stdout)

    def test_worker_startup_rejects_registered_directory_without_path_leak(self) -> None:
        with TemporaryDirectory() as temp_dir:
            result = self._run_worker_script(
                [
                    "--host",
                    "127.0.0.1",
                    "--token",
                    "token",
                    "--dataset-manifest",
                    f"synthetic-demo={temp_dir}",
                ]
            )

        self.assertEqual(2, result.returncode)
        self.assertIn("error=registered_path_not_found", result.stdout)
        self.assertNotIn(temp_dir, result.stdout)

    def test_worker_registry_env_supports_semicolon_separated_mappings(self) -> None:
        worker_script = self._load_worker_script()
        with TemporaryDirectory() as temp_dir:
            manifest_a = Path(temp_dir) / "manifest_a.csv"
            manifest_b = Path(temp_dir) / "manifest_b.csv"
            old_value = os.environ.get("PI_DATASET_MANIFESTS")
            os.environ["PI_DATASET_MANIFESTS"] = f"synthetic-demo={manifest_a};holdout-demo={manifest_b}"
            try:
                values = worker_script._mapping_values_from_args_or_env(None, env_name="PI_DATASET_MANIFESTS")
                registry = worker_script._parse_mapping(values, option_name="PI_DATASET_MANIFESTS")
            finally:
                if old_value is None:
                    os.environ.pop("PI_DATASET_MANIFESTS", None)
                else:
                    os.environ["PI_DATASET_MANIFESTS"] = old_value

        self.assertEqual(
            {
                "synthetic-demo": str(manifest_a),
                "holdout-demo": str(manifest_b),
            },
            registry,
        )

    def test_worker_startup_rejects_path_like_public_artifact_id(self) -> None:
        with TemporaryDirectory() as temp_dir:
            artifact = Path(temp_dir) / "public_report.json"
            artifact.write_text('{"status":"ok","summary":"Aggregate only."}', encoding="utf-8")
            result = self._run_worker_script(
                [
                    "--host",
                    "127.0.0.1",
                    "--token",
                    "token",
                    "--public-artifact",
                    f"report.json={artifact}",
                ]
            )

        self.assertEqual(2, result.returncode)
        self.assertIn("error=invalid_registry_id", result.stdout)
        self.assertNotIn(temp_dir, result.stdout)

    def test_worker_startup_rejects_private_like_public_artifact_id(self) -> None:
        with TemporaryDirectory() as temp_dir:
            artifact = Path(temp_dir) / "public_report.json"
            artifact.write_text('{"status":"ok","summary":"Aggregate only."}', encoding="utf-8")
            result = self._run_worker_script(
                [
                    "--host",
                    "127.0.0.1",
                    "--token",
                    "token",
                    "--public-artifact",
                    f"private-artifact-123={artifact}",
                ]
            )

        self.assertEqual(2, result.returncode)
        self.assertIn("error=invalid_public_artifact_id", result.stdout)
        self.assertNotIn("private-artifact-123", result.stdout)
        self.assertNotIn(temp_dir, result.stdout)

    def test_worker_startup_rejects_sensitive_public_artifact_file(self) -> None:
        with TemporaryDirectory() as temp_dir:
            artifact = Path(temp_dir) / "public_report.json"
            artifact.write_text('{"summary":"patient_id: P12345 at /data/fundus/a.png"}', encoding="utf-8")
            result = self._run_worker_script(
                [
                    "--host",
                    "127.0.0.1",
                    "--token",
                    "token",
                    "--public-artifact",
                    f"pub-report-abc123={artifact}",
                ]
            )

        self.assertEqual(2, result.returncode)
        self.assertIn("error=public_artifact_failed_release_validation", result.stdout)
        self.assertNotIn("P12345", result.stdout)
        self.assertNotIn("/data/fundus", result.stdout)
        self.assertNotIn(temp_dir, result.stdout)


class PC2ReadinessScriptTests(unittest.TestCase):
    def _run_readiness_script(self, args: list[str], env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
        command_env = dict(os.environ)
        command_env.update(env or {})
        return subprocess.run(
            [sys.executable, "scripts/check_pc2_readiness.py", *args],
            cwd=Path(__file__).resolve().parents[1],
            env=command_env,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
        )

    def _write_registry_files(self, temp_dir: str) -> tuple[Path, Path, Path]:
        temp_path = Path(temp_dir)
        manifest = temp_path / "manifest.csv"
        manifest.write_text(
            "patient_id,image_path,image_hash,split,label\n"
            "P10001,/data/fundus/a.png,h1,train,0\n",
            encoding="utf-8",
        )
        metrics = temp_path / "metrics.json"
        metrics.write_text(json.dumps({"auc": 0.7}), encoding="utf-8")
        artifact = temp_path / "artifact.json"
        artifact.write_text(json.dumps({"status": "ok", "summary": "Aggregate public artifact."}), encoding="utf-8")
        return manifest, metrics, artifact

    def test_pc2_readiness_validates_inputs_without_printing_paths_or_token(self) -> None:
        with TemporaryDirectory() as temp_dir:
            manifest, metrics, artifact = self._write_registry_files(temp_dir)

            result = self._run_readiness_script(
                [
                    "--host",
                    "127.0.0.1",
                    "--token",
                    "worker-token",
                    "--dataset-manifest",
                    f"synthetic-demo={manifest}",
                    "--metrics-file",
                    f"baseline-metrics={metrics}",
                    "--public-artifact",
                    f"pub-report-abc123={artifact}",
                ]
            )

        self.assertEqual(0, result.returncode, msg=result.stdout + result.stderr)
        self.assertIn("pc2_readiness=ok", result.stdout)
        self.assertIn("worker_token=present", result.stdout)
        self.assertIn("dataset_manifests=ok", result.stdout)
        self.assertIn("metrics_files=ok", result.stdout)
        self.assertIn("public_artifacts=ok", result.stdout)
        self.assertIn("llama_cpp=skipped", result.stdout)
        self.assertNotIn("worker-token", result.stdout)
        self.assertNotIn(temp_dir, result.stdout)
        self.assertNotIn("/data/fundus", result.stdout)

    def test_pc2_readiness_rejects_registered_directory_without_path_leak(self) -> None:
        with TemporaryDirectory() as temp_dir:
            evidence_path = Path(temp_dir) / "pc2_readiness.json"
            result = self._run_readiness_script(
                [
                    "--host",
                    "127.0.0.1",
                    "--token",
                    "worker-token",
                    "--dataset-manifest",
                    f"synthetic-demo={temp_dir}",
                    "--evidence-out",
                    str(evidence_path),
                ]
            )
            evidence = json.loads(evidence_path.read_text(encoding="utf-8"))

        self.assertEqual(2, result.returncode)
        self.assertIn("pc2_readiness=failed", result.stdout)
        self.assertIn("error=registered_path_not_found", result.stdout)
        self.assertEqual("failed", evidence["overall_status"])
        self.assertNotIn(temp_dir, result.stdout)
        self.assertNotIn(temp_dir, json.dumps(evidence))
        self.assertNotIn("worker-token", result.stdout)

    def test_pc2_readiness_accepts_registry_env_without_cli_path_args(self) -> None:
        with TemporaryDirectory() as temp_dir:
            manifest, metrics, artifact = self._write_registry_files(temp_dir)

            result = self._run_readiness_script(
                ["--host", "127.0.0.1", "--token", "worker-token"],
                env={
                    "PI_DATASET_MANIFESTS": f"synthetic-demo={manifest}",
                    "PI_METRICS_FILES": f"baseline-metrics={metrics}",
                    "PI_PUBLIC_ARTIFACTS": f"pub-report-abc123={artifact}",
                },
            )

        self.assertEqual(0, result.returncode, msg=result.stdout + result.stderr)
        self.assertIn("pc2_readiness=ok", result.stdout)
        self.assertIn("dataset_manifests=ok", result.stdout)
        self.assertIn("metrics_files=ok", result.stdout)
        self.assertIn("public_artifacts=ok", result.stdout)
        self.assertNotIn("worker-token", result.stdout)
        self.assertNotIn(temp_dir, result.stdout)
        self.assertNotIn("/data/fundus", result.stdout)

    def test_pc2_readiness_writes_public_evidence_without_paths_or_token(self) -> None:
        with TemporaryDirectory() as temp_dir:
            manifest, metrics, artifact = self._write_registry_files(temp_dir)
            evidence_path = Path(temp_dir) / "pc2_readiness.json"

            result = self._run_readiness_script(
                [
                    "--host",
                    "127.0.0.1",
                    "--token",
                    "worker-token",
                    "--dataset-manifest",
                    f"synthetic-demo={manifest}",
                    "--metrics-file",
                    f"baseline-metrics={metrics}",
                    "--public-artifact",
                    f"pub-report-abc123={artifact}",
                    "--session-id",
                    "demo-session-001",
                    "--evidence-out",
                    str(evidence_path),
                ]
            )
            evidence = json.loads(evidence_path.read_text(encoding="utf-8"))

        self.assertEqual(0, result.returncode, msg=result.stdout + result.stderr)
        self.assertIn("evidence_out=pc2_readiness.json", result.stdout)
        self.assertEqual(1, evidence["schema_version"])
        self.assertEqual("ok", evidence["overall_status"])
        self.assertEqual("loopback", evidence["worker"]["bind"])
        self.assertEqual("present", evidence["worker"]["auth"])
        self.assertEqual("ok", evidence["checks"]["dataset_manifests"])
        self.assertEqual("ok", evidence["checks"]["public_artifacts"])
        self.assertEqual("skipped", evidence["checks"]["llama_cpp"])
        self.assertIn(evidence["checks"]["source"], {"ok", "not_traceable"})
        self.assertIn(evidence["source"]["git"], {"present", "missing"})
        self.assertIn("revision", evidence["source"])
        self.assertTrue(evidence["public_payload_safe"])
        self.assertNotIn("worker-token", json.dumps(evidence))
        self.assertNotIn(temp_dir, json.dumps(evidence))
        self.assertNotIn("/data/fundus", json.dumps(evidence))
        self.assertNotIn("worker-token", result.stdout)
        self.assertNotIn(temp_dir, result.stdout)

    def test_pc2_readiness_evidence_records_worker_identity_without_endpoint_leak(self) -> None:
        with TemporaryDirectory() as temp_dir:
            manifest, metrics, artifact = self._write_registry_files(temp_dir)
            evidence_path = Path(temp_dir) / "pc2_readiness.json"

            result = self._run_readiness_script(
                [
                    "--host",
                    "192.168.56.20",
                    "--token",
                    "worker-token",
                    "--allow-client",
                    "192.0.2.10",
                    "--dataset-manifest",
                    f"synthetic-demo={manifest}",
                    "--metrics-file",
                    f"baseline-metrics={metrics}",
                    "--public-artifact",
                    f"pub-report-abc123={artifact}",
                    "--session-id",
                    "demo-session-001",
                    "--evidence-out",
                    str(evidence_path),
                ]
            )
            evidence = json.loads(evidence_path.read_text(encoding="utf-8"))

        self.assertEqual(0, result.returncode, msg=result.stdout + result.stderr)
        self.assertEqual("direct_ip", evidence["worker"]["bind"])
        self.assertEqual(_expected_worker_identity("192.168.56.20", 9000, "worker-token"), evidence["worker"]["worker_identity"])
        self.assertNotIn("bind_host", evidence["worker"])
        self.assertNotIn("bind_port", evidence["worker"])
        self.assertEqual("demo-session-001", evidence["session_id"])
        self.assertNotIn("192.168.56.20", json.dumps(evidence))
        self.assertNotIn("9000", json.dumps(evidence))
        self.assertNotIn("worker-token", json.dumps(evidence))
        self.assertNotIn("192.168.56.20", result.stdout)
        self.assertNotIn("demo-session-001", result.stdout)

    def test_pc2_readiness_reports_untraceable_source_without_failing_by_default(self) -> None:
        with TemporaryDirectory() as temp_dir:
            manifest, metrics, artifact = self._write_registry_files(temp_dir)
            source_dir = Path(temp_dir) / "copied-source-without-git"
            source_dir.mkdir()
            evidence_path = Path(temp_dir) / "pc2_readiness.json"

            result = self._run_readiness_script(
                [
                    "--host",
                    "127.0.0.1",
                    "--token",
                    "worker-token",
                    "--source-dir",
                    str(source_dir),
                    "--dataset-manifest",
                    f"synthetic-demo={manifest}",
                    "--metrics-file",
                    f"baseline-metrics={metrics}",
                    "--public-artifact",
                    f"pub-report-abc123={artifact}",
                    "--evidence-out",
                    str(evidence_path),
                ]
            )
            evidence = json.loads(evidence_path.read_text(encoding="utf-8"))

        self.assertEqual(0, result.returncode, msg=result.stdout + result.stderr)
        self.assertIn("source_git=missing", result.stdout)
        self.assertIn("source_revision=unknown", result.stdout)
        self.assertIn("pc2_readiness=ok", result.stdout)
        self.assertEqual("not_traceable", evidence["checks"]["source"])
        self.assertEqual("missing", evidence["source"]["git"])
        self.assertIs(False, evidence["source"]["traceable"])
        self.assertNotIn(temp_dir, result.stdout)
        self.assertNotIn(temp_dir, json.dumps(evidence))
        self.assertNotIn("worker-token", result.stdout)

    def test_pc2_readiness_require_git_source_rejects_no_git_source_without_path_leak(self) -> None:
        with TemporaryDirectory() as temp_dir:
            source_dir = Path(temp_dir) / "copied-source-without-git"
            source_dir.mkdir()
            evidence_path = Path(temp_dir) / "pc2_readiness.json"
            result = self._run_readiness_script(
                [
                    "--host",
                    "127.0.0.1",
                    "--token",
                    "worker-token",
                    "--source-dir",
                    str(source_dir),
                    "--require-git-source",
                    "--evidence-out",
                    str(evidence_path),
                ]
            )
            evidence = json.loads(evidence_path.read_text(encoding="utf-8"))

        self.assertEqual(2, result.returncode)
        self.assertIn("pc2_readiness=failed", result.stdout)
        self.assertIn("error=source_not_traceable", result.stdout)
        self.assertEqual("failed", evidence["overall_status"])
        self.assertEqual("not_traceable", evidence["checks"]["source"])
        self.assertNotIn(temp_dir, result.stdout)
        self.assertNotIn(temp_dir, json.dumps(evidence))
        self.assertNotIn("worker-token", result.stdout)

    def test_pc2_readiness_rejects_invalid_session_id_without_writing_evidence(self) -> None:
        with TemporaryDirectory() as temp_dir:
            evidence_path = Path(temp_dir) / "pc2_readiness.json"
            result = self._run_readiness_script(
                [
                    "--host",
                    "127.0.0.1",
                    "--token",
                    "worker-token",
                    "--session-id",
                    "patient_id:P12345",
                    "--evidence-out",
                    str(evidence_path),
                ]
            )

        self.assertEqual(2, result.returncode)
        self.assertIn("pc2_readiness=failed", result.stdout)
        self.assertIn("error=invalid_session_id", result.stdout)
        self.assertFalse(evidence_path.exists())
        self.assertNotIn("patient_id", result.stdout)
        self.assertNotIn("P12345", result.stdout)

    def test_pc2_readiness_rejects_missing_registered_file_without_path_leak(self) -> None:
        with TemporaryDirectory() as temp_dir:
            missing = Path(temp_dir) / "missing.csv"
            result = self._run_readiness_script(
                [
                    "--host",
                    "127.0.0.1",
                    "--token",
                    "worker-token",
                    "--dataset-manifest",
                    f"synthetic-demo={missing}",
                ]
            )

        self.assertEqual(2, result.returncode)
        self.assertIn("pc2_readiness=failed", result.stdout)
        self.assertIn("error=registered_path_not_found", result.stdout)
        self.assertNotIn("worker-token", result.stdout)
        self.assertNotIn(temp_dir, result.stdout)

    def test_pc2_readiness_require_llm_reports_waiting_without_endpoint(self) -> None:
        result = self._run_readiness_script(
            ["--host", "127.0.0.1", "--token", "worker-token", "--require-llm"],
            env={"LLAMA_CPP_BASE_URL": "http://127.0.0.1:9"},
        )

        self.assertEqual(3, result.returncode)
        self.assertIn("pc2_readiness=failed", result.stdout)
        self.assertIn("llama_cpp=waiting_for_llm", result.stdout)
        self.assertNotIn("127.0.0.1:9", result.stdout)
        self.assertNotIn("worker-token", result.stdout)

    def test_validate_pc2_readiness_evidence_rejects_loopback_when_direct_bind_required(self) -> None:
        with TemporaryDirectory() as temp_dir:
            evidence_path = Path(temp_dir) / "pc2_readiness.json"
            evidence_path.write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "overall_status": "ok",
                        "worker": {"bind": "loopback", "allow_clients": "present", "auth": "present"},
                        "inputs": {"dataset_manifests_count": 1, "metrics_files_count": 1, "public_artifacts_count": 1},
                        "checks": {
                            "dataset_manifests": "ok",
                            "metrics_files": "ok",
                            "public_artifacts": "ok",
                            "llama_cpp": "ok",
                        },
                        "public_payload_safe": True,
                    }
                ),
                encoding="utf-8",
            )

            result = subprocess.run(
                [
                    sys.executable,
                    "scripts/validate_pc2_readiness_evidence.py",
                    str(evidence_path),
                    "--require-direct-bind",
                    "--require-llm-ready",
                ],
                cwd=Path(__file__).resolve().parents[1],
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                check=False,
            )

        self.assertEqual(4, result.returncode)
        self.assertIn("evidence_status=not_direct_bind", result.stdout)

    def test_validate_pc2_readiness_evidence_requires_bind_host_for_direct_bind(self) -> None:
        with TemporaryDirectory() as temp_dir:
            evidence_path = Path(temp_dir) / "pc2_readiness.json"
            evidence_path.write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "overall_status": "ok",
                        "worker": {"bind": "direct_ip", "allow_clients": "present", "auth": "present"},
                        "inputs": {"dataset_manifests_count": 1, "metrics_files_count": 1, "public_artifacts_count": 1},
                        "checks": {
                            "dataset_manifests": "ok",
                            "metrics_files": "ok",
                            "public_artifacts": "ok",
                            "llama_cpp": "ok",
                        },
                        "public_payload_safe": True,
                    }
                ),
                encoding="utf-8",
            )

            result = subprocess.run(
                [
                    sys.executable,
                    "scripts/validate_pc2_readiness_evidence.py",
                    str(evidence_path),
                    "--require-direct-bind",
                    "--require-llm-ready",
                ],
                cwd=Path(__file__).resolve().parents[1],
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                check=False,
            )

        self.assertEqual(4, result.returncode)
        self.assertIn("evidence_status=missing_bind_host", result.stdout)

    def test_validate_pc2_readiness_evidence_requires_allow_clients_for_direct_bind(self) -> None:
        with TemporaryDirectory() as temp_dir:
            evidence_path = Path(temp_dir) / "pc2_readiness.json"
            evidence_path.write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "overall_status": "ok",
                        "worker": {
                            "bind": "direct_ip",
                            "bind_host": "192.168.56.20",
                            "bind_port": 9000,
                            "allow_clients": "not_configured",
                            "auth": "present",
                        },
                        "inputs": {"dataset_manifests_count": 1, "metrics_files_count": 1, "public_artifacts_count": 1},
                        "checks": {
                            "dataset_manifests": "ok",
                            "metrics_files": "ok",
                            "public_artifacts": "ok",
                            "llama_cpp": "ok",
                        },
                        "public_payload_safe": True,
                    }
                ),
                encoding="utf-8",
            )

            result = subprocess.run(
                [
                    sys.executable,
                    "scripts/validate_pc2_readiness_evidence.py",
                    str(evidence_path),
                    "--require-direct-bind",
                    "--require-llm-ready",
                ],
                cwd=Path(__file__).resolve().parents[1],
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                check=False,
            )

        self.assertEqual(4, result.returncode)
        self.assertIn("evidence_status=missing_allow_clients", result.stdout)

    def test_validate_pc2_readiness_evidence_requires_bind_port_for_direct_bind(self) -> None:
        with TemporaryDirectory() as temp_dir:
            evidence_path = Path(temp_dir) / "pc2_readiness.json"
            evidence_path.write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "overall_status": "ok",
                        "worker": {
                            "bind": "direct_ip",
                            "bind_host": "192.168.56.20",
                            "allow_clients": "present",
                            "auth": "present",
                        },
                        "inputs": {"dataset_manifests_count": 1, "metrics_files_count": 1, "public_artifacts_count": 1},
                        "checks": {
                            "dataset_manifests": "ok",
                            "metrics_files": "ok",
                            "public_artifacts": "ok",
                            "llama_cpp": "ok",
                        },
                        "public_payload_safe": True,
                    }
                ),
                encoding="utf-8",
            )

            result = subprocess.run(
                [
                    sys.executable,
                    "scripts/validate_pc2_readiness_evidence.py",
                    str(evidence_path),
                    "--require-direct-bind",
                    "--require-llm-ready",
                ],
                cwd=Path(__file__).resolve().parents[1],
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                check=False,
            )

        self.assertEqual(4, result.returncode)
        self.assertIn("evidence_status=missing_bind_port", result.stdout)

    def test_validate_pc2_readiness_evidence_rejects_llm_waiting_when_required(self) -> None:
        with TemporaryDirectory() as temp_dir:
            evidence_path = Path(temp_dir) / "pc2_readiness.json"
            evidence_path.write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "overall_status": "ok",
                        "worker": {
                            "bind": "direct_ip",
                            "bind_host": "192.168.56.20",
                            "bind_port": 9000,
                            "allow_clients": "present",
                            "auth": "present",
                        },
                        "inputs": {"dataset_manifests_count": 1, "metrics_files_count": 1, "public_artifacts_count": 1},
                        "checks": {
                            "dataset_manifests": "ok",
                            "metrics_files": "ok",
                            "public_artifacts": "ok",
                            "llama_cpp": "waiting_for_llm",
                        },
                        "public_payload_safe": True,
                    }
                ),
                encoding="utf-8",
            )

            result = subprocess.run(
                [
                    sys.executable,
                    "scripts/validate_pc2_readiness_evidence.py",
                    str(evidence_path),
                    "--require-direct-bind",
                    "--require-llm-ready",
                ],
                cwd=Path(__file__).resolve().parents[1],
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                check=False,
            )

        self.assertEqual(5, result.returncode)
        self.assertIn("evidence_status=llm_not_ready", result.stdout)

    def test_validate_pc2_readiness_evidence_rejects_untraceable_source_when_required(self) -> None:
        with TemporaryDirectory() as temp_dir:
            evidence_path = Path(temp_dir) / "pc2_readiness.json"
            evidence_path.write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "overall_status": "ok",
                        "worker": {
                            "bind": "direct_ip",
                            "bind_host": "192.168.56.20",
                            "bind_port": 9000,
                            "allow_clients": "present",
                            "auth": "present",
                        },
                        "inputs": {"dataset_manifests_count": 1, "metrics_files_count": 1, "public_artifacts_count": 1},
                        "checks": {
                            "source": "not_traceable",
                            "dataset_manifests": "ok",
                            "metrics_files": "ok",
                            "public_artifacts": "ok",
                            "llama_cpp": "ok",
                        },
                        "source": {
                            "git": "missing",
                            "revision": "unknown",
                            "dirty": "unknown",
                            "changed_files_count": 0,
                            "traceable": False,
                        },
                        "public_payload_safe": True,
                    }
                ),
                encoding="utf-8",
            )

            result = subprocess.run(
                [
                    sys.executable,
                    "scripts/validate_pc2_readiness_evidence.py",
                    str(evidence_path),
                    "--require-direct-bind",
                    "--require-llm-ready",
                    "--require-source-traceable",
                ],
                cwd=Path(__file__).resolve().parents[1],
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                check=False,
            )

        self.assertEqual(6, result.returncode)
        self.assertIn("evidence_status=source_not_traceable", result.stdout)

    def test_validate_pc2_readiness_evidence_accepts_direct_llm_ready_evidence(self) -> None:
        with TemporaryDirectory() as temp_dir:
            evidence_path = Path(temp_dir) / "pc2_readiness.json"
            evidence_path.write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "overall_status": "ok",
                        "worker": {
                            "bind": "direct_ip",
                            "bind_host": "192.168.56.20",
                            "bind_port": 9000,
                            "allow_clients": "present",
                            "auth": "present",
                        },
                        "inputs": {"dataset_manifests_count": 1, "metrics_files_count": 1, "public_artifacts_count": 1},
                        "checks": {
                            "dataset_manifests": "ok",
                            "metrics_files": "ok",
                            "public_artifacts": "ok",
                            "llama_cpp": "ok",
                        },
                        "public_payload_safe": True,
                    }
                ),
                encoding="utf-8",
            )

            result = subprocess.run(
                [
                    sys.executable,
                    "scripts/validate_pc2_readiness_evidence.py",
                    str(evidence_path),
                    "--require-direct-bind",
                    "--require-llm-ready",
                ],
                cwd=Path(__file__).resolve().parents[1],
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                check=False,
            )

        self.assertEqual(0, result.returncode, msg=result.stdout + result.stderr)
        self.assertIn("evidence_status=ok", result.stdout)

    def test_validate_pc2_readiness_evidence_accepts_worker_identity_without_raw_endpoint(self) -> None:
        with TemporaryDirectory() as temp_dir:
            evidence_path = Path(temp_dir) / "pc2_readiness.json"
            evidence_path.write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "overall_status": "ok",
                        "worker": {
                            "bind": "direct_ip",
                            "worker_identity": _expected_worker_identity("192.168.56.20", 9000, "worker-token"),
                            "allow_clients": "present",
                            "auth": "present",
                        },
                        "inputs": {"dataset_manifests_count": 1, "metrics_files_count": 1, "public_artifacts_count": 1},
                        "checks": {
                            "dataset_manifests": "ok",
                            "metrics_files": "ok",
                            "public_artifacts": "ok",
                            "llama_cpp": "ok",
                        },
                        "public_payload_safe": True,
                    }
                ),
                encoding="utf-8",
            )

            result = subprocess.run(
                [
                    sys.executable,
                    "scripts/validate_pc2_readiness_evidence.py",
                    str(evidence_path),
                    "--require-direct-bind",
                    "--require-llm-ready",
                ],
                cwd=Path(__file__).resolve().parents[1],
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                check=False,
            )

        self.assertEqual(0, result.returncode, msg=result.stdout + result.stderr)
        self.assertIn("evidence_status=ok", result.stdout)


class PlanConsistencyTests(unittest.TestCase):
    def _load_plan_checker(self):
        import importlib.util

        root = Path(__file__).resolve().parents[1]
        spec = importlib.util.spec_from_file_location("check_plan_consistency", root / "scripts" / "check_plan_consistency.py")
        self.assertIsNotNone(spec)
        self.assertIsNotNone(spec.loader)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_plan_consistency_checker_passes(self) -> None:
        result = subprocess.run(
            [sys.executable, "scripts/check_plan_consistency.py"],
            cwd=Path(__file__).resolve().parents[1],
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
        )
        self.assertEqual(result.returncode, 0, msg=result.stdout + result.stderr)
        self.assertIn("plan_consistency=ok", result.stdout)
        self.assertIn("red_team_coverage=loaded", result.stdout)

    def test_plan_consistency_checker_validates_test_evidence_refs(self) -> None:
        checker = self._load_plan_checker()

        self.assertTrue(
            checker.test_ref_exists(
                "tests/test_goal_loop.py::GoalStoreTests::test_multi_step_command_args_are_rejected_before_approval"
            )
        )
        self.assertFalse(checker.test_ref_exists("tests/test_goal_loop.py::GoalStoreTests::test_missing_case"))

    def test_plan_consistency_checker_rejects_removed_non_direct_ip_artifacts(self) -> None:
        checker = self._load_plan_checker()
        with TemporaryDirectory() as temp_dir:
            temp_root = Path(temp_dir)
            (temp_root / "scripts" / "__pycache__").mkdir(parents=True)
            (temp_root / "docs").mkdir()
            (temp_root / "scripts" / "check_tailscale.py").write_text("# stale helper\n", encoding="utf-8")
            (temp_root / "scripts" / "__pycache__" / "check_tailscale.cpython-313.pyc").write_bytes(b"stale")
            (temp_root / "docs" / "tailscale_access.md").write_text("stale docs\n", encoding="utf-8")

            errors: list[str] = []
            old_root = checker.ROOT
            checker.ROOT = temp_root
            try:
                checker._check_removed_non_direct_ip_artifacts(errors)
            finally:
                checker.ROOT = old_root

        self.assertIn("forbidden_removed_file=scripts/check_tailscale.py", errors)
        self.assertIn("forbidden_removed_file=docs/tailscale_access.md", errors)
        self.assertIn("forbidden_removed_file=scripts/__pycache__/check_tailscale.cpython-313.pyc", errors)

    def test_plan_consistency_checker_rejects_stale_active_plan_claims(self) -> None:
        checker = self._load_plan_checker()
        self.assertTrue(hasattr(checker, "_check_stale_active_plan_claims"))
        with TemporaryDirectory() as temp_dir:
            temp_root = Path(temp_dir)
            active_plan = temp_root / "docs" / "implementation_plan.md"
            active_plan.parent.mkdir(parents=True)
            active_plan.write_text(
                "## Current State\n"
                "- The secure PC2 worker, remote client, persistent goal loop, and data-analysis capabilities are not implemented yet.\n",
                encoding="utf-8",
            )

            errors: list[str] = []
            old_root = checker.ROOT
            checker.ROOT = temp_root
            try:
                checker._check_stale_active_plan_claims(errors)
            finally:
                checker.ROOT = old_root

        self.assertIn(
            "stale_active_plan_claim=docs/implementation_plan.md:not_implemented_yet",
            errors,
        )

    def test_plan_consistency_checker_rejects_hardcoded_test_runtime(self) -> None:
        checker = self._load_plan_checker()
        with TemporaryDirectory() as temp_dir:
            temp_root = Path(temp_dir)
            (temp_root / "README.md").write_text("Ran 268 tests in 96.978s\n", encoding="utf-8")
            for relative in [
                "docs/README.ko.md",
                "docs/README.en.md",
                "docs/installation.ko.md",
                "docs/usage.ko.md",
                "docs/examples.ko.md",
                "docs/two_machine_setup.ko.md",
                "docs/coscientist_comparison.ko.md",
                "docs/architecture.md",
                "docs/implementation_plan.md",
                "docs/direct_ip_access.md",
                "docs/pi_agent_acceptance_audit.md",
                "docs/pi_agent_capability_authoring.md",
                "docs/pi_agent_frontend_contract.md",
                "docs/pi_agent_goal_state_machine.md",
                "docs/github_publish_checklist.md",
                "docs/verification_report.md",
            ]:
                path = temp_root / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("clean\n", encoding="utf-8")

            errors: list[str] = []
            old_root = checker.ROOT
            checker.ROOT = temp_root
            try:
                checker._check_forbidden_active_patterns(errors)
            finally:
                checker.ROOT = old_root

        self.assertIn(
            "forbidden_pattern file=README.md reason=do not hard-code environment-dependent test runtime",
            errors,
        )

    def test_plan_consistency_checker_rejects_mandatory_two_pc_marketing_phrase(self) -> None:
        checker = self._load_plan_checker()
        with TemporaryDirectory() as temp_dir:
            temp_root = Path(temp_dir)
            (temp_root / "README.md").write_text(
                "병원/연구실 내부망에서 local LLM 기반 co-scientist 흐름을 검증하는 2대 PC 데모\n",
                encoding="utf-8",
            )
            for relative in [
                "docs/README.ko.md",
                "docs/README.en.md",
                "docs/installation.ko.md",
                "docs/usage.ko.md",
                "docs/examples.ko.md",
                "docs/two_machine_setup.ko.md",
                "docs/coscientist_comparison.ko.md",
                "docs/architecture.md",
                "docs/implementation_plan.md",
                "docs/direct_ip_access.md",
                "docs/pi_agent_acceptance_audit.md",
                "docs/pi_agent_capability_authoring.md",
                "docs/pi_agent_frontend_contract.md",
                "docs/pi_agent_goal_state_machine.md",
                "docs/github_publish_checklist.md",
                "docs/verification_report.md",
            ]:
                path = temp_root / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("clean\n", encoding="utf-8")

            errors: list[str] = []
            old_root = checker.ROOT
            checker.ROOT = temp_root
            try:
                checker._check_forbidden_active_patterns(errors)
            finally:
                checker.ROOT = old_root

        self.assertIn(
            "forbidden_pattern file=README.md reason=describe PC1/PC2 as role boundaries first, not a mandatory two-PC demo",
            errors,
        )

    def test_plan_consistency_checker_rejects_architecture_first_boundary_copy(self) -> None:
        checker = self._load_plan_checker()
        with TemporaryDirectory() as temp_dir:
            temp_root = Path(temp_dir)
            (temp_root / "README.md").write_text(
                "병원/연구실 내부망을 가정한 local LLM 기반 co-scientist와 PC1/PC2 보안 경계 데모\n",
                encoding="utf-8",
            )
            for relative in [
                "docs/README.ko.md",
                "docs/README.en.md",
                "docs/installation.ko.md",
                "docs/usage.ko.md",
                "docs/examples.ko.md",
                "docs/two_machine_setup.ko.md",
                "docs/coscientist_comparison.ko.md",
                "docs/architecture.md",
                "docs/implementation_plan.md",
                "docs/direct_ip_access.md",
                "docs/pi_agent_acceptance_audit.md",
                "docs/pi_agent_capability_authoring.md",
                "docs/pi_agent_frontend_contract.md",
                "docs/pi_agent_goal_state_machine.md",
                "docs/github_publish_checklist.md",
                "docs/verification_report.md",
            ]:
                path = temp_root / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("clean\n", encoding="utf-8")

            errors: list[str] = []
            old_root = checker.ROOT
            checker.ROOT = temp_root
            try:
                checker._check_forbidden_active_patterns(errors)
            finally:
                checker.ROOT = old_root

        self.assertIn(
            "forbidden_pattern file=README.md reason=avoid awkward architecture-first wording in user-facing copy",
            errors,
        )


class DeploymentEvidenceBundleTests(unittest.TestCase):
    def _write_pc2_evidence(
        self,
        path: Path,
        *,
        bind: str = "direct_ip",
        llama_cpp: str = "ok",
        bind_host: str = "192.168.56.20",
        bind_port: int = 9000,
        session_id: str = "demo-session-001",
        generated_at_utc: str | None = None,
        allow_clients: str = "present",
        worker_identity: str | None = None,
        include_raw_endpoint: bool = True,
        source_traceable: bool | None = None,
    ) -> None:
        generated_at_utc = generated_at_utc or datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
        worker_payload = {
            "bind": bind,
            "allow_clients": allow_clients,
            "auth": "present",
        }
        if worker_identity is not None:
            worker_payload["worker_identity"] = worker_identity
        if include_raw_endpoint:
            worker_payload["bind_host"] = bind_host
            worker_payload["bind_port"] = bind_port
        checks = {
            "dataset_manifests": "ok",
            "metrics_files": "ok",
            "public_artifacts": "ok",
            "llama_cpp": llama_cpp,
        }
        payload = {
            "schema_version": 1,
            "session_id": session_id,
            "generated_at_utc": generated_at_utc,
            "overall_status": "ok",
            "worker": worker_payload,
            "inputs": {"dataset_manifests_count": 1, "metrics_files_count": 1, "public_artifacts_count": 1},
            "checks": checks,
            "public_payload_safe": True,
        }
        if source_traceable is not None:
            checks["source"] = "ok" if source_traceable else "not_traceable"
            payload["source"] = {
                "git": "present" if source_traceable else "missing",
                "revision": "abcdef123456" if source_traceable else "unknown",
                "dirty": False if source_traceable else "unknown",
                "changed_files_count": 0,
                "traceable": source_traceable,
            }
        path.write_text(json.dumps(payload), encoding="utf-8")

    def _write_direct_ip_evidence(
        self,
        path: Path,
        *,
        is_loopback: bool = False,
        llm_propose: str = "ok",
        session_id: str = "demo-session-001",
        generated_at_utc: str | None = None,
        worker_port: int = 9000,
        worker_url: str | None = None,
        worker_identity: str | None = None,
        include_worker_url: bool = True,
        transport: str = "https_private",
    ) -> None:
        generated_at_utc = generated_at_utc or datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
        payload = {
            "schema_version": 1,
            "session_id": session_id,
            "generated_at_utc": generated_at_utc,
            "overall_status": "ok",
            "network": {"is_loopback": is_loopback, "transport": transport},
            "inputs": {"manifest_id": "synthetic-demo", "artifact_id": "pub-report-abc123"},
            "checks": {
                "health": "ok",
                "analyze_data": "ok",
                "finalize_report": "ok",
                "artifact": "ok",
                "llm_propose": llm_propose,
            },
            "public_payload_safe": True,
        }
        if include_worker_url:
            payload["worker_url"] = worker_url or f"https://192.168.56.20:{worker_port}"
        if worker_identity is not None:
            payload["worker_identity"] = worker_identity
        path.write_text(
            json.dumps(payload),
            encoding="utf-8",
        )

    def _write_reboot_recovery_evidence(
        self,
        path: Path,
        *,
        session_id: str = "demo-session-001",
        overall_status: str = "ok",
        reboot_safety_status: str = "ready",
        worker_service_active: bool = True,
        generated_at_utc: str | None = None,
    ) -> None:
        generated_at_utc = generated_at_utc or datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
        checks = {
            "linger": True,
            "worker_service_enabled": True,
            "worker_service_active": worker_service_active,
            "llama_restart_policy": True,
            "llama_container_running": True,
            "llama_container_healthy": True,
            "active_login_policy": reboot_safety_status == "ready",
        }
        payload = {
            "schema_version": 1,
            "session_id": session_id,
            "generated_at_utc": generated_at_utc,
            "overall_status": overall_status,
            "checks": checks,
            "worker": {
                "linger": "yes",
                "service_enabled": "enabled",
                "service_active": "active" if worker_service_active else "failed",
            },
            "llama_cpp": {"restart": "unless-stopped", "state": "running", "health": "healthy"},
            "operator_safety": {
                "active_login_sessions_count": 1,
                "current_user_login_sessions_count": 1,
                "other_user_login_sessions_count": 0,
                "tmux_login_sessions_count": 0,
                "extra_login_sessions_present": reboot_safety_status != "ready",
                "reboot_safety_status": reboot_safety_status,
            },
            "public_payload_safe": True,
        }
        path.write_text(json.dumps(payload), encoding="utf-8")

    def _run_bundle_validator(self, pc2_path: Path, direct_ip_path: Path, *extra_args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [
                sys.executable,
                "scripts/validate_deployment_evidence.py",
                "--pc2-readiness",
                str(pc2_path),
                "--direct-ip",
                str(direct_ip_path),
                *extra_args,
            ],
            cwd=Path(__file__).resolve().parents[1],
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
        )

    def _run_go_no_go(self, *args: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, "scripts/pi_agent_go_no_go.py", *args],
            cwd=Path(__file__).resolve().parents[1],
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
        )

    def test_deployment_evidence_accepts_strict_pc2_and_direct_ip_evidence(self) -> None:
        with TemporaryDirectory() as temp_dir:
            pc2_path = Path(temp_dir) / "pc2.json"
            direct_ip_path = Path(temp_dir) / "direct_ip.json"
            self._write_pc2_evidence(pc2_path)
            self._write_direct_ip_evidence(direct_ip_path)

            result = self._run_bundle_validator(pc2_path, direct_ip_path)

        self.assertEqual(0, result.returncode, msg=result.stdout + result.stderr)
        self.assertIn("deployment_evidence_status=ok", result.stdout)

    def test_deployment_evidence_rejects_raw_http_even_with_deprecated_opt_in(self) -> None:
        with TemporaryDirectory() as temp_dir:
            pc2_path = Path(temp_dir) / "pc2.json"
            direct_ip_path = Path(temp_dir) / "direct_ip.json"
            self._write_pc2_evidence(pc2_path)
            self._write_direct_ip_evidence(
                direct_ip_path,
                worker_url="http://192.168.56.20:9000",
                transport="plain_http_private",
            )

            result = self._run_bundle_validator(pc2_path, direct_ip_path, "--allow-insecure-http")

        self.assertEqual(4, result.returncode)
        self.assertIn("deployment_evidence_status=direct_ip_invalid:insecure_transport", result.stdout)

    def test_deployment_evidence_rejects_untraceable_pc2_source_when_required(self) -> None:
        with TemporaryDirectory() as temp_dir:
            pc2_path = Path(temp_dir) / "pc2.json"
            direct_ip_path = Path(temp_dir) / "direct_ip.json"
            self._write_pc2_evidence(pc2_path, source_traceable=False)
            self._write_direct_ip_evidence(direct_ip_path)

            result = self._run_bundle_validator(pc2_path, direct_ip_path, "--require-source-traceable")

        self.assertEqual(6, result.returncode)
        self.assertIn("deployment_evidence_status=pc2_source_not_traceable", result.stdout)
        self.assertIn("next_step=use_clean_git_checkout_and_rerun_pc2_readiness", result.stdout)

    def test_deployment_evidence_accepts_matching_worker_identity_without_raw_endpoint(self) -> None:
        with TemporaryDirectory() as temp_dir:
            worker_identity = _expected_worker_identity("192.168.56.20", 9000, "worker-token")
            pc2_path = Path(temp_dir) / "pc2.json"
            direct_ip_path = Path(temp_dir) / "direct_ip.json"
            self._write_pc2_evidence(
                pc2_path,
                worker_identity=worker_identity,
                include_raw_endpoint=False,
            )
            self._write_direct_ip_evidence(
                direct_ip_path,
                worker_identity=worker_identity,
                include_worker_url=False,
            )

            result = self._run_bundle_validator(pc2_path, direct_ip_path)

        self.assertEqual(0, result.returncode, msg=result.stdout + result.stderr)
        self.assertIn("deployment_evidence_status=ok", result.stdout)
        self.assertNotIn("192.168.56.20", result.stdout)
        self.assertNotIn("9000", result.stdout)

    def test_deployment_evidence_rejects_pc2_loopback_even_if_direct_ip_is_ready(self) -> None:
        with TemporaryDirectory() as temp_dir:
            pc2_path = Path(temp_dir) / "pc2.json"
            direct_ip_path = Path(temp_dir) / "direct_ip.json"
            self._write_pc2_evidence(pc2_path, bind="loopback")
            self._write_direct_ip_evidence(direct_ip_path)

            result = self._run_bundle_validator(pc2_path, direct_ip_path)

        self.assertEqual(4, result.returncode)
        self.assertIn("deployment_evidence_status=pc2_not_direct_bind", result.stdout)

    def test_deployment_evidence_rejects_direct_bind_without_allow_clients(self) -> None:
        with TemporaryDirectory() as temp_dir:
            pc2_path = Path(temp_dir) / "pc2.json"
            direct_ip_path = Path(temp_dir) / "direct_ip.json"
            self._write_pc2_evidence(pc2_path, allow_clients="not_configured")
            self._write_direct_ip_evidence(direct_ip_path)

            result = self._run_bundle_validator(pc2_path, direct_ip_path)

        self.assertEqual(4, result.returncode)
        self.assertIn("deployment_evidence_status=pc2_missing_allow_clients", result.stdout)
        self.assertIn("next_step=set_pc2_allow_client_and_rerun_readiness", result.stdout)

    def test_deployment_evidence_rejects_direct_ip_loopback_even_if_pc2_is_ready(self) -> None:
        with TemporaryDirectory() as temp_dir:
            pc2_path = Path(temp_dir) / "pc2.json"
            direct_ip_path = Path(temp_dir) / "direct_ip.json"
            self._write_pc2_evidence(pc2_path)
            self._write_direct_ip_evidence(direct_ip_path, is_loopback=True)

            result = self._run_bundle_validator(pc2_path, direct_ip_path)

        self.assertEqual(4, result.returncode)
        self.assertIn("deployment_evidence_status=not_two_machine", result.stdout)
        self.assertIn("next_step=rerun_direct_ip_check_against_pc2_private_ip", result.stdout)

    def test_deployment_evidence_rejects_either_llm_not_ready(self) -> None:
        with TemporaryDirectory() as temp_dir:
            pc2_path = Path(temp_dir) / "pc2.json"
            direct_ip_path = Path(temp_dir) / "direct_ip.json"
            self._write_pc2_evidence(pc2_path, llama_cpp="ok")
            self._write_direct_ip_evidence(direct_ip_path, llm_propose="waiting_for_llm")

            result = self._run_bundle_validator(pc2_path, direct_ip_path)

        self.assertEqual(5, result.returncode)
        self.assertIn("deployment_evidence_status=worker_llm_not_ready", result.stdout)
        self.assertIn("next_step=start_pc2_llama_cpp_and_rerun_direct_ip_llm_check", result.stdout)

    def test_deployment_evidence_rejects_mismatched_pc2_bind_host_and_worker_url(self) -> None:
        with TemporaryDirectory() as temp_dir:
            pc2_path = Path(temp_dir) / "pc2.json"
            direct_ip_path = Path(temp_dir) / "direct_ip.json"
            self._write_pc2_evidence(pc2_path, bind_host="192.168.56.21")
            self._write_direct_ip_evidence(direct_ip_path)

            result = self._run_bundle_validator(pc2_path, direct_ip_path)

        self.assertEqual(6, result.returncode)
        self.assertIn("deployment_evidence_status=evidence_mismatch", result.stdout)
        self.assertIn("next_step=rerun_both_evidence_with_same_session_host_port", result.stdout)
        self.assertNotIn("192.168.56.20", result.stdout)
        self.assertNotIn("192.168.56.21", result.stdout)

    def test_deployment_evidence_rejects_mismatched_pc2_bind_port_and_worker_url(self) -> None:
        with TemporaryDirectory() as temp_dir:
            pc2_path = Path(temp_dir) / "pc2.json"
            direct_ip_path = Path(temp_dir) / "direct_ip.json"
            self._write_pc2_evidence(pc2_path, bind_port=9001)
            self._write_direct_ip_evidence(direct_ip_path, worker_port=9000)

            result = self._run_bundle_validator(pc2_path, direct_ip_path)

        self.assertEqual(6, result.returncode)
        self.assertIn("deployment_evidence_status=evidence_mismatch", result.stdout)
        self.assertNotIn("9000", result.stdout)
        self.assertNotIn("9001", result.stdout)

    def test_deployment_evidence_rejects_mismatched_session_id(self) -> None:
        with TemporaryDirectory() as temp_dir:
            pc2_path = Path(temp_dir) / "pc2.json"
            direct_ip_path = Path(temp_dir) / "direct_ip.json"
            self._write_pc2_evidence(pc2_path, session_id="demo-session-001")
            self._write_direct_ip_evidence(direct_ip_path, session_id="demo-session-002")

            result = self._run_bundle_validator(pc2_path, direct_ip_path)

        self.assertEqual(6, result.returncode)
        self.assertIn("deployment_evidence_status=evidence_mismatch", result.stdout)
        self.assertNotIn("demo-session-001", result.stdout)
        self.assertNotIn("demo-session-002", result.stdout)

    def test_deployment_evidence_rejects_invalid_session_id(self) -> None:
        with TemporaryDirectory() as temp_dir:
            pc2_path = Path(temp_dir) / "pc2.json"
            direct_ip_path = Path(temp_dir) / "direct_ip.json"
            self._write_pc2_evidence(pc2_path, session_id="bad/session")
            self._write_direct_ip_evidence(direct_ip_path, session_id="bad/session")

            result = self._run_bundle_validator(pc2_path, direct_ip_path)

        self.assertEqual(6, result.returncode)
        self.assertIn("deployment_evidence_status=evidence_mismatch", result.stdout)
        self.assertNotIn("bad/session", result.stdout)

    def test_deployment_evidence_rejects_stale_pc2_readiness_evidence(self) -> None:
        with TemporaryDirectory() as temp_dir:
            pc2_path = Path(temp_dir) / "pc2.json"
            direct_ip_path = Path(temp_dir) / "direct_ip.json"
            self._write_pc2_evidence(pc2_path, generated_at_utc="2000-01-01T00:00:00Z")
            self._write_direct_ip_evidence(direct_ip_path)

            result = self._run_bundle_validator(pc2_path, direct_ip_path)

        self.assertEqual(6, result.returncode)
        self.assertIn("deployment_evidence_status=evidence_stale", result.stdout)
        self.assertIn("next_step=rerun_both_evidence_with_fresh_session", result.stdout)
        self.assertNotIn("2000-01-01", result.stdout)

    def test_deployment_evidence_invalid_json_prints_regeneration_steps_without_paths(self) -> None:
        with TemporaryDirectory() as temp_dir:
            pc2_path = Path(temp_dir) / "pc2.json"
            direct_ip_path = Path(temp_dir) / "direct_ip.json"
            pc2_path.write_text("{not-json", encoding="utf-8")
            self._write_direct_ip_evidence(direct_ip_path)

            result = self._run_bundle_validator(pc2_path, direct_ip_path)

        self.assertEqual(2, result.returncode)
        self.assertIn("deployment_evidence_status=invalid_json", result.stdout)
        self.assertIn("next_step=run_pc2_readiness", result.stdout)
        self.assertIn("next_step=run_direct_ip_check", result.stdout)
        self.assertNotIn(str(pc2_path), result.stdout)
        self.assertNotIn(str(direct_ip_path), result.stdout)

    def test_go_no_go_requires_two_evidence_files_without_leaking_paths(self) -> None:
        result = self._run_go_no_go()

        self.assertEqual(4, result.returncode)
        self.assertIn("plan_consistency=ok", result.stdout)
        self.assertIn("pc2_readiness=missing", result.stdout)
        self.assertIn("direct_ip=missing", result.stdout)
        self.assertIn("next_step=run_pc2_readiness", result.stdout)
        self.assertIn("next_step=run_direct_ip_check", result.stdout)
        self.assertIn("go_no_go_status=missing_evidence", result.stdout)
        self.assertNotIn(str(Path(__file__).resolve().parents[1]), result.stdout)

    def test_go_no_go_requires_reboot_evidence_when_release_gate_enabled(self) -> None:
        with TemporaryDirectory() as temp_dir:
            pc2_path = Path(temp_dir) / "pc2.json"
            direct_ip_path = Path(temp_dir) / "direct_ip.json"
            self._write_pc2_evidence(pc2_path)
            self._write_direct_ip_evidence(direct_ip_path)

            result = self._run_go_no_go(
                "--pc2-readiness",
                str(pc2_path),
                "--direct-ip",
                str(direct_ip_path),
                "--require-reboot-recovery",
            )

        self.assertEqual(4, result.returncode)
        self.assertIn("reboot_recovery=missing", result.stdout)
        self.assertIn("post_reboot_direct_ip=missing", result.stdout)
        self.assertIn("next_step=run_pc2_reboot_recovery_and_post_reboot_direct_check", result.stdout)
        self.assertIn("go_no_go_status=missing_evidence", result.stdout)
        self.assertNotIn(temp_dir, result.stdout)

    def test_go_no_go_rejects_partial_reboot_evidence_without_recollecting_valid_inputs(self) -> None:
        with TemporaryDirectory() as temp_dir:
            pc2_path = Path(temp_dir) / "pc2.json"
            direct_ip_path = Path(temp_dir) / "direct_ip.json"
            reboot_path = Path(temp_dir) / "reboot.json"
            self._write_pc2_evidence(pc2_path)
            self._write_direct_ip_evidence(direct_ip_path)
            self._write_reboot_recovery_evidence(reboot_path)

            result = self._run_go_no_go(
                "--pc2-readiness",
                str(pc2_path),
                "--direct-ip",
                str(direct_ip_path),
                "--reboot-recovery",
                str(reboot_path),
            )

        self.assertEqual(4, result.returncode)
        self.assertIn("reboot_recovery=provided", result.stdout)
        self.assertIn("post_reboot_direct_ip=missing", result.stdout)
        self.assertIn("next_step=run_pc2_reboot_recovery_and_post_reboot_direct_check", result.stdout)
        self.assertIn("go_no_go_status=missing_evidence", result.stdout)
        self.assertNotIn("next_step=run_pc2_readiness", result.stdout)
        self.assertNotIn("next_step=run_direct_ip_check", result.stdout)

    def test_go_no_go_accepts_reboot_recovery_release_evidence(self) -> None:
        with TemporaryDirectory() as temp_dir:
            pc2_path = Path(temp_dir) / "pc2.json"
            direct_ip_path = Path(temp_dir) / "direct_ip.json"
            reboot_path = Path(temp_dir) / "reboot.json"
            post_reboot_path = Path(temp_dir) / "post_reboot.json"
            self._write_pc2_evidence(pc2_path, session_id="demo-session-001")
            self._write_direct_ip_evidence(direct_ip_path, session_id="demo-session-001")
            self._write_reboot_recovery_evidence(reboot_path, session_id="demo-session-001")
            self._write_direct_ip_evidence(post_reboot_path, session_id="demo-session-001")

            result = self._run_go_no_go(
                "--pc2-readiness",
                str(pc2_path),
                "--direct-ip",
                str(direct_ip_path),
                "--reboot-recovery",
                str(reboot_path),
                "--post-reboot-direct-ip",
                str(post_reboot_path),
                "--require-reboot-recovery",
            )

        self.assertEqual(0, result.returncode, msg=result.stdout + result.stderr)
        self.assertIn("pc2_readiness=ok", result.stdout)
        self.assertIn("direct_ip=ok", result.stdout)
        self.assertIn("reboot_recovery=ok", result.stdout)
        self.assertIn("post_reboot_direct_ip=ok", result.stdout)
        self.assertIn("deployment_evidence_status=ok", result.stdout)
        self.assertIn("go_no_go_status=ready", result.stdout)
        self.assertNotIn(temp_dir, result.stdout)

    def test_go_no_go_rejects_reboot_recovery_not_ready(self) -> None:
        with TemporaryDirectory() as temp_dir:
            pc2_path = Path(temp_dir) / "pc2.json"
            direct_ip_path = Path(temp_dir) / "direct_ip.json"
            reboot_path = Path(temp_dir) / "reboot.json"
            post_reboot_path = Path(temp_dir) / "post_reboot.json"
            self._write_pc2_evidence(pc2_path)
            self._write_direct_ip_evidence(direct_ip_path)
            self._write_reboot_recovery_evidence(
                reboot_path,
                overall_status="not_ready",
                reboot_safety_status="not_ready",
            )
            self._write_direct_ip_evidence(post_reboot_path)

            result = self._run_go_no_go(
                "--pc2-readiness",
                str(pc2_path),
                "--direct-ip",
                str(direct_ip_path),
                "--reboot-recovery",
                str(reboot_path),
                "--post-reboot-direct-ip",
                str(post_reboot_path),
                "--require-reboot-recovery",
            )

        self.assertEqual(6, result.returncode)
        self.assertIn("reboot_recovery=not_ready", result.stdout)
        self.assertIn("deployment_evidence_status=reboot_recovery_not_ready", result.stdout)
        self.assertIn("next_step=fix_pc2_reboot_recovery_and_rerun", result.stdout)
        self.assertIn("go_no_go_status=not_ready:reboot_recovery_not_ready", result.stdout)
        self.assertNotIn(temp_dir, result.stdout)

    def test_go_no_go_invalid_pc2_evidence_points_to_pc2_readiness_without_leaking_path(self) -> None:
        with TemporaryDirectory() as temp_dir:
            pc2_path = Path(temp_dir) / "pc2.json"
            direct_ip_path = Path(temp_dir) / "direct_ip.json"
            pc2_path.write_text("{not-json", encoding="utf-8")
            self._write_direct_ip_evidence(direct_ip_path)

            result = self._run_go_no_go(
                "--pc2-readiness",
                str(pc2_path),
                "--direct-ip",
                str(direct_ip_path),
            )

        self.assertEqual(2, result.returncode)
        self.assertIn("pc2_readiness=invalid_json", result.stdout)
        self.assertIn("direct_ip=ok", result.stdout)
        self.assertIn("next_step=run_pc2_readiness", result.stdout)
        self.assertIn("go_no_go_status=invalid_evidence", result.stdout)
        self.assertNotIn(str(pc2_path), result.stdout)

    def test_go_no_go_invalid_direct_ip_evidence_points_to_direct_smoke_without_leaking_path(self) -> None:
        with TemporaryDirectory() as temp_dir:
            pc2_path = Path(temp_dir) / "pc2.json"
            direct_ip_path = Path(temp_dir) / "direct_ip.json"
            self._write_pc2_evidence(pc2_path)
            direct_ip_path.write_text("{not-json", encoding="utf-8")

            result = self._run_go_no_go(
                "--pc2-readiness",
                str(pc2_path),
                "--direct-ip",
                str(direct_ip_path),
            )

        self.assertEqual(2, result.returncode)
        self.assertIn("pc2_readiness=ok", result.stdout)
        self.assertIn("direct_ip=invalid_json", result.stdout)
        self.assertIn("next_step=run_direct_ip_check", result.stdout)
        self.assertIn("go_no_go_status=invalid_evidence", result.stdout)
        self.assertNotIn(str(direct_ip_path), result.stdout)

    def test_go_no_go_invalid_both_evidence_files_prints_both_next_steps_without_leaking_paths(self) -> None:
        with TemporaryDirectory() as temp_dir:
            pc2_path = Path(temp_dir) / "pc2.json"
            direct_ip_path = Path(temp_dir) / "direct_ip.json"
            pc2_path.write_text("{not-json", encoding="utf-8")
            direct_ip_path.write_text("[not-json", encoding="utf-8")

            result = self._run_go_no_go(
                "--pc2-readiness",
                str(pc2_path),
                "--direct-ip",
                str(direct_ip_path),
            )

        self.assertEqual(2, result.returncode)
        self.assertIn("pc2_readiness=invalid_json", result.stdout)
        self.assertIn("direct_ip=invalid_json", result.stdout)
        self.assertIn("next_step=run_pc2_readiness", result.stdout)
        self.assertIn("next_step=run_direct_ip_check", result.stdout)
        self.assertIn("go_no_go_status=invalid_evidence", result.stdout)
        self.assertNotIn(str(pc2_path), result.stdout)
        self.assertNotIn(str(direct_ip_path), result.stdout)

    def test_go_no_go_reports_loaded_direct_evidence_problem_even_when_pc2_json_is_invalid(self) -> None:
        with TemporaryDirectory() as temp_dir:
            pc2_path = Path(temp_dir) / "pc2.json"
            direct_ip_path = Path(temp_dir) / "direct_ip.json"
            pc2_path.write_text("{not-json", encoding="utf-8")
            self._write_direct_ip_evidence(direct_ip_path, worker_url="http://example.com:9000")

            result = self._run_go_no_go(
                "--pc2-readiness",
                str(pc2_path),
                "--direct-ip",
                str(direct_ip_path),
            )

        self.assertEqual(2, result.returncode)
        self.assertIn("pc2_readiness=invalid_json", result.stdout)
        self.assertIn("direct_ip=worker_url_not_private", result.stdout)
        self.assertIn("next_step=run_pc2_readiness", result.stdout)
        self.assertIn("next_step=rerun_direct_ip_check_against_pc2_private_ip", result.stdout)
        self.assertIn("go_no_go_status=invalid_evidence", result.stdout)
        self.assertNotIn("example.com", result.stdout)

    def test_go_no_go_accepts_strict_pc2_and_direct_ip_evidence(self) -> None:
        with TemporaryDirectory() as temp_dir:
            pc2_path = Path(temp_dir) / "pc2.json"
            direct_ip_path = Path(temp_dir) / "direct_ip.json"
            self._write_pc2_evidence(pc2_path)
            self._write_direct_ip_evidence(direct_ip_path)

            result = self._run_go_no_go(
                "--pc2-readiness",
                str(pc2_path),
                "--direct-ip",
                str(direct_ip_path),
            )

        self.assertEqual(0, result.returncode, msg=result.stdout + result.stderr)
        self.assertIn("pc2_readiness=ok", result.stdout)
        self.assertIn("direct_ip=ok", result.stdout)
        self.assertIn("deployment_evidence_status=ok", result.stdout)
        self.assertIn("go_no_go_status=ready", result.stdout)

    def test_go_no_go_rejects_raw_http_even_with_deprecated_opt_in(self) -> None:
        with TemporaryDirectory() as temp_dir:
            pc2_path = Path(temp_dir) / "pc2.json"
            direct_ip_path = Path(temp_dir) / "direct_ip.json"
            self._write_pc2_evidence(pc2_path)
            self._write_direct_ip_evidence(
                direct_ip_path,
                worker_url="http://192.168.56.20:9000",
                transport="plain_http_private",
            )

            result = self._run_go_no_go(
                "--pc2-readiness",
                str(pc2_path),
                "--direct-ip",
                str(direct_ip_path),
                "--allow-insecure-http",
            )

        self.assertEqual(4, result.returncode)
        self.assertIn("direct_ip=insecure_transport", result.stdout)
        self.assertIn("deployment_evidence_status=direct_ip_invalid:insecure_transport", result.stdout)
        self.assertIn("go_no_go_status=not_ready:direct_ip_invalid:insecure_transport", result.stdout)

    def test_go_no_go_rejects_untraceable_pc2_source_when_required(self) -> None:
        with TemporaryDirectory() as temp_dir:
            pc2_path = Path(temp_dir) / "pc2.json"
            direct_ip_path = Path(temp_dir) / "direct_ip.json"
            self._write_pc2_evidence(pc2_path, source_traceable=False)
            self._write_direct_ip_evidence(direct_ip_path)

            result = self._run_go_no_go(
                "--pc2-readiness",
                str(pc2_path),
                "--direct-ip",
                str(direct_ip_path),
                "--require-source-traceable",
            )

        self.assertEqual(6, result.returncode)
        self.assertIn("pc2_readiness=source_not_traceable", result.stdout)
        self.assertIn("deployment_evidence_status=pc2_source_not_traceable", result.stdout)
        self.assertIn("next_step=use_clean_git_checkout_and_rerun_pc2_readiness", result.stdout)
        self.assertIn("go_no_go_status=not_ready:pc2_source_not_traceable", result.stdout)

    def test_go_no_go_rejects_mismatched_pc2_bind_host_and_worker_url(self) -> None:
        with TemporaryDirectory() as temp_dir:
            pc2_path = Path(temp_dir) / "pc2.json"
            direct_ip_path = Path(temp_dir) / "direct_ip.json"
            self._write_pc2_evidence(pc2_path, bind_host="192.168.56.21")
            self._write_direct_ip_evidence(direct_ip_path)

            result = self._run_go_no_go(
                "--pc2-readiness",
                str(pc2_path),
                "--direct-ip",
                str(direct_ip_path),
            )

        self.assertEqual(6, result.returncode)
        self.assertIn("evidence_consistency=worker_host_mismatch", result.stdout)
        self.assertIn("next_step=rerun_both_evidence_with_same_session_host_port", result.stdout)
        self.assertIn("go_no_go_status=not_ready:evidence_mismatch", result.stdout)
        self.assertNotIn("192.168.56.20", result.stdout)
        self.assertNotIn("192.168.56.21", result.stdout)

    def test_go_no_go_rejects_mismatched_pc2_bind_port_and_worker_url(self) -> None:
        with TemporaryDirectory() as temp_dir:
            pc2_path = Path(temp_dir) / "pc2.json"
            direct_ip_path = Path(temp_dir) / "direct_ip.json"
            self._write_pc2_evidence(pc2_path, bind_port=9001)
            self._write_direct_ip_evidence(direct_ip_path, worker_port=9000)

            result = self._run_go_no_go(
                "--pc2-readiness",
                str(pc2_path),
                "--direct-ip",
                str(direct_ip_path),
            )

        self.assertEqual(6, result.returncode)
        self.assertIn("evidence_consistency=worker_port_mismatch", result.stdout)
        self.assertIn("next_step=rerun_both_evidence_with_same_session_host_port", result.stdout)
        self.assertIn("go_no_go_status=not_ready:evidence_mismatch", result.stdout)
        self.assertNotIn("9000", result.stdout)
        self.assertNotIn("9001", result.stdout)

    def test_go_no_go_rejects_pc2_loopback_with_direct_host_next_step(self) -> None:
        with TemporaryDirectory() as temp_dir:
            pc2_path = Path(temp_dir) / "pc2.json"
            direct_ip_path = Path(temp_dir) / "direct_ip.json"
            self._write_pc2_evidence(pc2_path, bind="loopback")
            self._write_direct_ip_evidence(direct_ip_path)

            result = self._run_go_no_go(
                "--pc2-readiness",
                str(pc2_path),
                "--direct-ip",
                str(direct_ip_path),
            )

        self.assertEqual(4, result.returncode)
        self.assertIn("pc2_readiness=not_direct_bind", result.stdout)
        self.assertIn("deployment_evidence_status=pc2_not_direct_bind", result.stdout)
        self.assertIn("next_step=rerun_pc2_readiness_with_direct_host", result.stdout)
        self.assertIn("go_no_go_status=not_ready:pc2_not_direct_bind", result.stdout)

    def test_go_no_go_rejects_direct_bind_without_allow_clients(self) -> None:
        with TemporaryDirectory() as temp_dir:
            pc2_path = Path(temp_dir) / "pc2.json"
            direct_ip_path = Path(temp_dir) / "direct_ip.json"
            self._write_pc2_evidence(pc2_path, allow_clients="not_configured")
            self._write_direct_ip_evidence(direct_ip_path)

            result = self._run_go_no_go(
                "--pc2-readiness",
                str(pc2_path),
                "--direct-ip",
                str(direct_ip_path),
            )

        self.assertEqual(4, result.returncode)
        self.assertIn("pc2_readiness=missing_allow_clients", result.stdout)
        self.assertIn("deployment_evidence_status=pc2_missing_allow_clients", result.stdout)
        self.assertIn("next_step=set_pc2_allow_client_and_rerun_readiness", result.stdout)
        self.assertIn("go_no_go_status=not_ready:pc2_missing_allow_clients", result.stdout)

    def test_go_no_go_rejects_pc2_llm_not_ready_with_readiness_next_step(self) -> None:
        with TemporaryDirectory() as temp_dir:
            pc2_path = Path(temp_dir) / "pc2.json"
            direct_ip_path = Path(temp_dir) / "direct_ip.json"
            self._write_pc2_evidence(pc2_path, llama_cpp="waiting_for_llm")
            self._write_direct_ip_evidence(direct_ip_path)

            result = self._run_go_no_go(
                "--pc2-readiness",
                str(pc2_path),
                "--direct-ip",
                str(direct_ip_path),
            )

        self.assertEqual(5, result.returncode)
        self.assertIn("pc2_readiness=llm_not_ready", result.stdout)
        self.assertIn("deployment_evidence_status=pc2_llm_not_ready", result.stdout)
        self.assertIn("next_step=start_pc2_llama_cpp_and_rerun_readiness", result.stdout)
        self.assertIn("go_no_go_status=not_ready:pc2_llm_not_ready", result.stdout)

    def test_go_no_go_rejects_worker_llm_not_ready_with_direct_ip_next_step(self) -> None:
        with TemporaryDirectory() as temp_dir:
            pc2_path = Path(temp_dir) / "pc2.json"
            direct_ip_path = Path(temp_dir) / "direct_ip.json"
            self._write_pc2_evidence(pc2_path)
            self._write_direct_ip_evidence(direct_ip_path, llm_propose="waiting_for_llm")

            result = self._run_go_no_go(
                "--pc2-readiness",
                str(pc2_path),
                "--direct-ip",
                str(direct_ip_path),
            )

        self.assertEqual(5, result.returncode)
        self.assertIn("direct_ip=llm_not_ready", result.stdout)
        self.assertIn("deployment_evidence_status=worker_llm_not_ready", result.stdout)
        self.assertIn("next_step=start_pc2_llama_cpp_and_rerun_direct_ip_llm_check", result.stdout)
        self.assertIn("go_no_go_status=not_ready:worker_llm_not_ready", result.stdout)

    def test_go_no_go_rejects_dual_llm_not_ready_with_both_next_steps(self) -> None:
        with TemporaryDirectory() as temp_dir:
            pc2_path = Path(temp_dir) / "pc2.json"
            direct_ip_path = Path(temp_dir) / "direct_ip.json"
            self._write_pc2_evidence(pc2_path, llama_cpp="waiting_for_llm")
            self._write_direct_ip_evidence(direct_ip_path, llm_propose="waiting_for_llm")

            result = self._run_go_no_go(
                "--pc2-readiness",
                str(pc2_path),
                "--direct-ip",
                str(direct_ip_path),
            )

        self.assertEqual(5, result.returncode)
        self.assertIn("pc2_readiness=llm_not_ready", result.stdout)
        self.assertIn("direct_ip=llm_not_ready", result.stdout)
        self.assertIn("deployment_evidence_status=pc2_llm_not_ready", result.stdout)
        self.assertIn("deployment_evidence_status=worker_llm_not_ready", result.stdout)
        self.assertIn("next_step=start_pc2_llama_cpp_and_rerun_readiness", result.stdout)
        self.assertIn("next_step=start_pc2_llama_cpp_and_rerun_direct_ip_llm_check", result.stdout)
        self.assertIn("go_no_go_status=not_ready:pc2_llm_not_ready", result.stdout)

    def test_go_no_go_rejects_public_worker_url_with_direct_ip_next_step(self) -> None:
        with TemporaryDirectory() as temp_dir:
            pc2_path = Path(temp_dir) / "pc2.json"
            direct_ip_path = Path(temp_dir) / "direct_ip.json"
            self._write_pc2_evidence(pc2_path)
            self._write_direct_ip_evidence(direct_ip_path, worker_url="http://example.com:9000")

            result = self._run_go_no_go(
                "--pc2-readiness",
                str(pc2_path),
                "--direct-ip",
                str(direct_ip_path),
            )

        self.assertEqual(4, result.returncode)
        self.assertIn("direct_ip=worker_url_not_private", result.stdout)
        self.assertIn("deployment_evidence_status=direct_ip_invalid:worker_url_not_private", result.stdout)
        self.assertIn("next_step=rerun_direct_ip_check_against_pc2_private_ip", result.stdout)
        self.assertIn("go_no_go_status=not_ready:direct_ip_invalid:worker_url_not_private", result.stdout)
        self.assertNotIn("example.com", result.stdout)

    def test_go_no_go_rejects_mismatched_session_id(self) -> None:
        with TemporaryDirectory() as temp_dir:
            pc2_path = Path(temp_dir) / "pc2.json"
            direct_ip_path = Path(temp_dir) / "direct_ip.json"
            self._write_pc2_evidence(pc2_path, session_id="demo-session-001")
            self._write_direct_ip_evidence(direct_ip_path, session_id="demo-session-002")

            result = self._run_go_no_go(
                "--pc2-readiness",
                str(pc2_path),
                "--direct-ip",
                str(direct_ip_path),
            )

        self.assertEqual(6, result.returncode)
        self.assertIn("evidence_consistency=session_id_mismatch", result.stdout)
        self.assertIn("next_step=rerun_both_evidence_with_same_session_host_port", result.stdout)
        self.assertIn("go_no_go_status=not_ready:evidence_mismatch", result.stdout)
        self.assertNotIn("demo-session-001", result.stdout)
        self.assertNotIn("demo-session-002", result.stdout)

    def test_go_no_go_rejects_invalid_session_id(self) -> None:
        with TemporaryDirectory() as temp_dir:
            pc2_path = Path(temp_dir) / "pc2.json"
            direct_ip_path = Path(temp_dir) / "direct_ip.json"
            self._write_pc2_evidence(pc2_path, session_id="bad/session")
            self._write_direct_ip_evidence(direct_ip_path, session_id="bad/session")

            result = self._run_go_no_go(
                "--pc2-readiness",
                str(pc2_path),
                "--direct-ip",
                str(direct_ip_path),
            )

        self.assertEqual(6, result.returncode)
        self.assertIn("evidence_consistency=invalid_session_id", result.stdout)
        self.assertIn("next_step=rerun_both_evidence_with_same_session_host_port", result.stdout)
        self.assertIn("go_no_go_status=not_ready:evidence_mismatch", result.stdout)
        self.assertNotIn("bad/session", result.stdout)

    def test_go_no_go_rejects_stale_direct_ip_evidence(self) -> None:
        with TemporaryDirectory() as temp_dir:
            pc2_path = Path(temp_dir) / "pc2.json"
            direct_ip_path = Path(temp_dir) / "direct_ip.json"
            self._write_pc2_evidence(pc2_path)
            self._write_direct_ip_evidence(direct_ip_path, generated_at_utc="2000-01-01T00:00:00Z")

            result = self._run_go_no_go(
                "--pc2-readiness",
                str(pc2_path),
                "--direct-ip",
                str(direct_ip_path),
            )

        self.assertEqual(6, result.returncode)
        self.assertIn("evidence_consistency=evidence_stale", result.stdout)
        self.assertIn("next_step=rerun_both_evidence_with_fresh_session", result.stdout)
        self.assertIn("go_no_go_status=not_ready:evidence_stale", result.stdout)
        self.assertNotIn("2000-01-01", result.stdout)


if __name__ == "__main__":
    unittest.main()
