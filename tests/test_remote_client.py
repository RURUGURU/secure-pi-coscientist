from __future__ import annotations

import json
import os
import threading
import time
import unittest
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from pi_agent.remote.client import RemoteWorkerClient, RemoteWorkerError


class ConfigurableHandler(BaseHTTPRequestHandler):
    status = HTTPStatus.OK
    payload: dict[str, Any] = {"status": "ok"}
    delay_seconds = 0.0
    last_headers: dict[str, str] = {}
    last_body: dict[str, Any] = {}
    last_path = ""

    def log_message(self, fmt: str, *args: Any) -> None:
        return

    def do_POST(self) -> None:
        type(self).last_path = self.path
        type(self).last_headers = {key: value for key, value in self.headers.items()}
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length).decode("utf-8")
        type(self).last_body = json.loads(raw) if raw else {}
        if self.delay_seconds:
            time.sleep(self.delay_seconds)
        self._send_json(type(self).payload, type(self).status)

    def do_GET(self) -> None:
        type(self).last_path = self.path
        type(self).last_headers = {key: value for key, value in self.headers.items()}
        if self.delay_seconds:
            time.sleep(self.delay_seconds)
        self._send_json(type(self).payload, type(self).status)

    def _send_json(self, payload: dict[str, Any], status: HTTPStatus) -> None:
        data = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        try:
            self.wfile.write(data)
        except BrokenPipeError:
            return


class RemoteClientTests(unittest.TestCase):
    def setUp(self) -> None:
        ConfigurableHandler.status = HTTPStatus.OK
        ConfigurableHandler.payload = {"status": "ok"}
        ConfigurableHandler.delay_seconds = 0.0
        ConfigurableHandler.last_headers = {}
        ConfigurableHandler.last_body = {}
        ConfigurableHandler.last_path = ""
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), ConfigurableHandler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        host, port = self.server.server_address
        self.client = RemoteWorkerClient(f"http://{host}:{port}", token="secret-token", timeout_seconds=1.0)

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)

    def test_run_step_adds_bearer_token_and_json_body(self) -> None:
        ConfigurableHandler.payload = {"status": "ok", "command": "analyze_data"}

        response = self.client.run_step("analyze_data", {"manifest_id": "synthetic-demo"})

        self.assertEqual("ok", response["status"])
        self.assertEqual("Bearer secret-token", ConfigurableHandler.last_headers["Authorization"])
        self.assertEqual("/api/worker/step", ConfigurableHandler.last_path)
        self.assertEqual(
            {"command": "analyze_data", "payload": {"manifest_id": "synthetic-demo"}},
            ConfigurableHandler.last_body,
        )

    def test_non_private_worker_url_is_rejected_before_request(self) -> None:
        for base_url in ("https://example.com", "http://8.8.8.8:9000", "http://token@192.168.0.20:9000"):
            with self.subTest(base_url=base_url):
                with self.assertRaises(ValueError) as caught:
                    RemoteWorkerClient(base_url, token="secret-token")
                self.assertIn("worker_url_not_private", str(caught.exception))
                self.assertEqual("", ConfigurableHandler.last_path)

    def test_numeric_private_overlay_plain_http_requires_opt_in(self) -> None:
        with self.assertRaises(ValueError) as caught:
            RemoteWorkerClient("http://100.64.0.10:9000", token="secret-token")

        self.assertIn("worker_url_insecure_http", str(caught.exception))

    def test_numeric_private_overlay_plain_http_is_allowed_with_opt_in(self) -> None:
        client = RemoteWorkerClient("http://100.64.0.10:9000", token="secret-token", allow_insecure_http=True)

        self.assertEqual("http://100.64.0.10:9000", client.base_url)

    def test_numeric_private_overlay_https_is_allowed_without_plain_http_opt_in(self) -> None:
        client = RemoteWorkerClient("https://100.64.0.10:9000", token="secret-token")

        self.assertEqual("https://100.64.0.10:9000", client.base_url)

    def test_timeout_can_be_configured_from_environment(self) -> None:
        old_timeout = os.environ.get("PI_WORKER_TIMEOUT_SECONDS")
        os.environ["PI_WORKER_TIMEOUT_SECONDS"] = "60"
        try:
            client = RemoteWorkerClient(self.client.base_url, token="secret-token")

            self.assertEqual(60.0, client.timeout_seconds)
        finally:
            if old_timeout is None:
                os.environ.pop("PI_WORKER_TIMEOUT_SECONDS", None)
            else:
                os.environ["PI_WORKER_TIMEOUT_SECONDS"] = old_timeout

    def test_explicit_timeout_overrides_environment(self) -> None:
        old_timeout = os.environ.get("PI_WORKER_TIMEOUT_SECONDS")
        os.environ["PI_WORKER_TIMEOUT_SECONDS"] = "60"
        try:
            client = RemoteWorkerClient(self.client.base_url, token="secret-token", timeout_seconds=2.0)

            self.assertEqual(2.0, client.timeout_seconds)
        finally:
            if old_timeout is None:
                os.environ.pop("PI_WORKER_TIMEOUT_SECONDS", None)
            else:
                os.environ["PI_WORKER_TIMEOUT_SECONDS"] = old_timeout

    def test_invalid_environment_timeout_fails_clearly(self) -> None:
        old_timeout = os.environ.get("PI_WORKER_TIMEOUT_SECONDS")
        os.environ["PI_WORKER_TIMEOUT_SECONDS"] = "not-a-number"
        try:
            with self.assertRaises(ValueError) as caught:
                RemoteWorkerClient(self.client.base_url, token="secret-token")

            self.assertIn("PI_WORKER_TIMEOUT_SECONDS", str(caught.exception))
        finally:
            if old_timeout is None:
                os.environ.pop("PI_WORKER_TIMEOUT_SECONDS", None)
            else:
                os.environ["PI_WORKER_TIMEOUT_SECONDS"] = old_timeout

    def test_worker_url_with_path_query_or_fragment_is_rejected_before_request(self) -> None:
        for base_url in (
            "http://192.168.0.20:9000/api/worker/step",
            "http://192.168.0.20:9000?token=debug-token",
            "http://192.168.0.20:9000#debug-token",
        ):
            with self.subTest(base_url=base_url):
                with self.assertRaises(ValueError) as caught:
                    RemoteWorkerClient(base_url, token="secret-token")
                self.assertIn("worker_url_not_private", str(caught.exception))
                self.assertEqual("", ConfigurableHandler.last_path)

    def test_path_like_artifact_ids_are_rejected_before_request(self) -> None:
        for artifact_id in ("/data/fundus/a.png", "../private", r"C:\data\fundus\a.png", "image.jpg"):
            with self.subTest(artifact_id=artifact_id):
                with self.assertRaises(RemoteWorkerError) as caught:
                    self.client.fetch_artifact(artifact_id)
                self.assertEqual("invalid_artifact_id", caught.exception.code)
                self.assertEqual("", ConfigurableHandler.last_path)

    def test_private_like_artifact_id_is_rejected_before_request(self) -> None:
        with self.assertRaises(RemoteWorkerError) as caught:
            self.client.fetch_artifact("private-artifact-123")

        self.assertEqual("invalid_artifact_id", caught.exception.code)
        self.assertEqual("", ConfigurableHandler.last_path)

    def test_timeout_maps_to_worker_unavailable_and_blocked_goal_phase(self) -> None:
        ConfigurableHandler.delay_seconds = 0.2
        client = RemoteWorkerClient(self.client.base_url, token="secret-token", timeout_seconds=0.01)

        with self.assertRaises(RemoteWorkerError) as caught:
            client.run_step("analyze_data", {"manifest_id": "synthetic-demo"})

        self.assertEqual("worker_unavailable", caught.exception.code)
        self.assertEqual("blocked", caught.exception.goal_phase)

    def test_http_401_maps_to_worker_unauthorized(self) -> None:
        ConfigurableHandler.status = HTTPStatus.UNAUTHORIZED
        ConfigurableHandler.payload = {"error": "unauthorized"}

        with self.assertRaises(RemoteWorkerError) as caught:
            self.client.run_step("analyze_data", {"manifest_id": "synthetic-demo"})

        self.assertEqual("worker_unauthorized", caught.exception.code)
        self.assertEqual(401, caught.exception.http_status)

    def test_http_403_maps_to_client_not_allowed(self) -> None:
        ConfigurableHandler.status = HTTPStatus.FORBIDDEN
        ConfigurableHandler.payload = {"error": "client_not_allowed"}

        with self.assertRaises(RemoteWorkerError) as caught:
            self.client.run_step("analyze_data", {"manifest_id": "synthetic-demo"})

        self.assertEqual("client_not_allowed", caught.exception.code)
        self.assertEqual(403, caught.exception.http_status)

    def test_unsafe_worker_response_is_rejected_at_ingress(self) -> None:
        # A compromised/buggy PC2 leaking a private path in an extra top-level
        # field must be rejected by PC1 before it is returned to a caller.
        ConfigurableHandler.payload = {
            "status": "ok",
            "command": "analyze_data",
            "debug_manifest_path": "/data/fundus/private.csv",
        }
        with self.assertRaises(RemoteWorkerError) as caught:
            self.client.run_step("analyze_data", {"manifest_id": "synthetic-demo"})
        self.assertEqual("worker_unsafe_response", caught.exception.code)

    def test_safe_worker_response_passes_ingress(self) -> None:
        ConfigurableHandler.payload = {"status": "ok", "command": "analyze_data", "public_output_type": "DataAnalysisCard"}
        response = self.client.run_step("analyze_data", {"manifest_id": "synthetic-demo"})
        self.assertEqual("ok", response["status"])

    def test_http_409_proposal_hash_mismatch_remains_visible(self) -> None:
        ConfigurableHandler.status = HTTPStatus.CONFLICT
        ConfigurableHandler.payload = {"error": "proposal_hash_mismatch", "status": "failed"}

        with self.assertRaises(RemoteWorkerError) as caught:
            self.client.post_json(
                "/api/goals/goal-012345abcdef/approve-proposal",
                {"step_id": "step-001", "proposal_hash": "bad"},
            )

        self.assertEqual("proposal_hash_mismatch", caught.exception.code)
        self.assertEqual(409, caught.exception.http_status)


if __name__ == "__main__":
    unittest.main()
