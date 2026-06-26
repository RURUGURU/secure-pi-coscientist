from __future__ import annotations

import http.client
import json
import os
import threading
import unittest
from http.server import BaseHTTPRequestHandler
from http.server import ThreadingHTTPServer
from typing import Any

from pi_agent.goals.approval import StepProposal
from pi_agent.llm.base import LLMRequest
from pi_agent.llm.llama_cpp_backend import LlamaCppBackend
from pi_agent.worker.server import make_worker_handler


class FixtureLLMBackend:
    name = "fixture"

    def __init__(self, response: str) -> None:
        self.response = response
        self.requests: list[LLMRequest] = []

    def generate(self, request: LLMRequest) -> str:
        self.requests.append(request)
        return self.response


class CapturingLlamaCppHandler(BaseHTTPRequestHandler):
    last_body: dict[str, Any] = {}

    def log_message(self, fmt: str, *args: Any) -> None:
        return

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length).decode("utf-8")
        type(self).last_body = json.loads(raw)
        payload = {
            "choices": [
                {
                    "message": {
                        "content": "Safe aggregate-only proposal.",
                    }
                }
            ]
        }
        data = json.dumps(payload).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class WorkerLLMBoundaryTests(unittest.TestCase):
    def test_llama_cpp_backend_reads_timeout_from_environment(self) -> None:
        old_base_url = os.environ.get("LLAMA_CPP_BASE_URL")
        old_model = os.environ.get("LLAMA_CPP_MODEL")
        old_timeout = os.environ.get("LLAMA_CPP_TIMEOUT_SECONDS")
        os.environ["LLAMA_CPP_BASE_URL"] = "http://127.0.0.1:8080"
        os.environ["LLAMA_CPP_MODEL"] = "qwen3.5-4b"
        os.environ["LLAMA_CPP_TIMEOUT_SECONDS"] = "180"
        old_max_tokens = os.environ.get("LLAMA_CPP_MAX_TOKENS")
        os.environ["LLAMA_CPP_MAX_TOKENS"] = "512"
        try:
            backend = LlamaCppBackend.from_env()

            self.assertEqual("http://127.0.0.1:8080", backend.base_url)
            self.assertEqual("qwen3.5-4b", backend.model)
            self.assertEqual(180.0, backend.timeout_seconds)
            self.assertEqual(512, backend.max_tokens)
        finally:
            if old_base_url is None:
                os.environ.pop("LLAMA_CPP_BASE_URL", None)
            else:
                os.environ["LLAMA_CPP_BASE_URL"] = old_base_url
            if old_model is None:
                os.environ.pop("LLAMA_CPP_MODEL", None)
            else:
                os.environ["LLAMA_CPP_MODEL"] = old_model
            if old_timeout is None:
                os.environ.pop("LLAMA_CPP_TIMEOUT_SECONDS", None)
            else:
                os.environ["LLAMA_CPP_TIMEOUT_SECONDS"] = old_timeout
            if old_max_tokens is None:
                os.environ.pop("LLAMA_CPP_MAX_TOKENS", None)
            else:
                os.environ["LLAMA_CPP_MAX_TOKENS"] = old_max_tokens

    def test_llama_cpp_generate_sends_bounded_max_tokens(self) -> None:
        CapturingLlamaCppHandler.last_body = {}
        server = ThreadingHTTPServer(("127.0.0.1", 0), CapturingLlamaCppHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        host, port = server.server_address
        try:
            backend = LlamaCppBackend(
                base_url=f"http://{host}:{port}",
                model="qwen3.5-4b",
                timeout_seconds=2,
                max_tokens=64,
            )

            text = backend.generate(LLMRequest(role="propose_hypothesis", prompt="safe prompt"))

            self.assertEqual("Safe aggregate-only proposal.", text)
            self.assertEqual(64, CapturingLlamaCppHandler.last_body["max_tokens"])
            self.assertFalse(CapturingLlamaCppHandler.last_body["stream"])
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)

    def _start_server(self, *, backend: FixtureLLMBackend | None = None):
        token = "worker-test-token"
        server = ThreadingHTTPServer(
            ("127.0.0.1", 0),
            make_worker_handler(
                token=token,
                allowed_clients={"127.0.0.1"},
                llm_backend=backend,
            ),
        )
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        return token, server, thread

    def _request(
        self,
        server: ThreadingHTTPServer,
        token: str,
        body: dict[str, Any],
    ) -> tuple[int, dict[str, Any]]:
        host, port = server.server_address
        conn = http.client.HTTPConnection(host, port, timeout=10)
        try:
            conn.request(
                "POST",
                "/api/worker/step",
                body=json.dumps(body).encode("utf-8"),
                headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"},
            )
            response = conn.getresponse()
            return response.status, json.loads(response.read().decode("utf-8"))
        finally:
            conn.close()

    def _stop_server(self, server: ThreadingHTTPServer, thread: threading.Thread) -> None:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)

    def test_missing_evidence_bundle_blocks_llm_command_before_backend_call(self) -> None:
        backend = FixtureLLMBackend("safe text")
        token, server, thread = self._start_server(backend=backend)
        try:
            status, payload = self._request(
                server,
                token,
                {"command": "propose_hypothesis", "payload": {"goal": "improve fundus classifier"}},
            )

            self.assertEqual(200, status)
            self.assertEqual("insufficient_evidence", payload["status"])
            self.assertEqual("insufficient_evidence", payload["error"])
            self.assertEqual([], backend.requests)
        finally:
            self._stop_server(server, thread)

    def test_empty_evidence_refs_prevent_step_proposal_creation(self) -> None:
        with self.assertRaises(ValueError):
            StepProposal.create(
                goal_id="goal-012345abcdef",
                step_id="step-001",
                command="analyze_data",
                command_args={"manifest_id": "synthetic-demo"},
                evidence_refs=[],
                summary="No evidence should not be allowed.",
            )

    def test_public_evidence_refs_allow_llm_backend_call(self) -> None:
        backend = FixtureLLMBackend("Propose one public-safe aggregate analysis step.")
        token, server, thread = self._start_server(backend=backend)
        try:
            status, payload = self._request(
                server,
                token,
                {
                    "command": "propose_hypothesis",
                    "payload": {
                        "goal": "improve fundus classifier",
                        "evidence_bundle": {
                            "refs": [
                                {
                                    "id": "data-inventory",
                                    "type": "DataAnalysisCard",
                                    "summary": "Two-row synthetic manifest summarized without row-level records.",
                                }
                            ]
                        },
                    },
                },
            )

            self.assertEqual(200, status)
            self.assertEqual("ok", payload["status"])
            llm_result = payload["public_event"]["llm_step_result"]
            self.assertEqual("LLMStepResult.v1", llm_result["schema"])
            self.assertEqual("propose_hypothesis", llm_result["command"])
            self.assertEqual("Propose one public-safe aggregate analysis step.", llm_result["hypothesis"])
            self.assertIn("released public evidence", payload["public_event"]["summary"])
            self.assertEqual("validated_model_summary", llm_result["public_text_source"])
            self.assertIs(False, payload["public_event"]["raw_model_text_released"])
            self.assertEqual("raw_llm_text_not_released", payload["public_event"]["release_policy"])
            self.assertEqual(1, len(backend.requests))
            prompt_payload = json.loads(backend.requests[0].prompt)
            evidence_bundle = prompt_payload["evidence_bundle"]
            self.assertEqual("pi_agent_public_harness.v1", evidence_bundle["protocol"])
            self.assertEqual("pc1_pi_orchestrator", evidence_bundle["sender_role"])
            self.assertEqual("pc2_secure_worker_llm", evidence_bundle["receiver_role"])
            self.assertEqual("released_public_evidence_refs", evidence_bundle["exchange_type"])
            self.assertEqual("data-inventory", evidence_bundle["refs"][0]["id"])
        finally:
            self._stop_server(server, thread)

    def test_invalid_evidence_protocol_blocks_llm_backend_call(self) -> None:
        backend = FixtureLLMBackend("This should not be called.")
        token, server, thread = self._start_server(backend=backend)
        try:
            status, payload = self._request(
                server,
                token,
                {
                    "command": "propose_hypothesis",
                    "payload": {
                        "goal": "improve fundus classifier",
                        "evidence_bundle": {
                            "protocol": "caller_private_chat.v1",
                            "sender_role": "untrusted_client",
                            "receiver_role": "pc2_secure_worker_llm",
                            "exchange_type": "raw_prompt",
                            "refs": [
                                {
                                    "id": "data-inventory",
                                    "type": "DataAnalysisCard",
                                    "summary": "Synthetic aggregate evidence.",
                                }
                            ],
                        },
                    },
                },
            )

            self.assertEqual(200, status)
            self.assertEqual("insufficient_evidence", payload["status"])
            self.assertEqual("invalid_evidence_protocol", payload["error"])
            self.assertEqual([], backend.requests)
        finally:
            self._stop_server(server, thread)

    def test_unsafe_llm_text_is_not_released_to_pc1(self) -> None:
        backend = FixtureLLMBackend("Inspect patient_id: P12345 at /data/fundus/P12345.png")
        token, server, thread = self._start_server(backend=backend)
        try:
            status, payload = self._request(
                server,
                token,
                {
                    "command": "propose_hypothesis",
                    "payload": {
                        "goal": "improve fundus classifier",
                        "evidence_bundle": {
                            "refs": [
                                {
                                    "id": "data-inventory",
                                    "type": "DataAnalysisCard",
                                    "summary": "Synthetic aggregate evidence.",
                                }
                            ]
                        },
                    },
                },
            )

            self.assertEqual(200, status)
            self.assertEqual("ok", payload["status"])
            self.assertIs(False, payload["public_event"]["raw_model_text_released"])
            self.assertEqual("raw_llm_text_not_released", payload["public_event"]["release_policy"])
            llm_result = payload["public_event"]["llm_step_result"]
            self.assertEqual("LLMStepResult.v1", llm_result["schema"])
            self.assertEqual("withheld_by_public_release_validator", llm_result["public_text_source"])
            self.assertEqual(1, len(backend.requests))
            self.assertNotIn("P12345", str(payload))
            self.assertNotIn("/data/fundus", str(payload))
        finally:
            self._stop_server(server, thread)

    def test_llm_unavailable_returns_waiting_without_fallback_when_evidence_is_present(self) -> None:
        old_base_url = os.environ.get("LLAMA_CPP_BASE_URL")
        os.environ["LLAMA_CPP_BASE_URL"] = "http://127.0.0.1:9"
        token, server, thread = self._start_server()
        try:
            status, payload = self._request(
                server,
                token,
                {
                    "command": "review_plan",
                    "payload": {
                        "goal": "review safe plan",
                        "evidence_bundle": {
                            "refs": [
                                {
                                    "id": "data-inventory",
                                    "type": "DataAnalysisCard",
                                    "summary": "Synthetic aggregate evidence.",
                                }
                            ]
                        },
                    },
                },
            )

            self.assertEqual(200, status)
            self.assertEqual("waiting_for_llm", payload["status"])
            self.assertIn("llama_cpp_unavailable", payload["error"])
            self.assertNotIn("fallback", str(payload).lower())
        finally:
            self._stop_server(server, thread)
            if old_base_url is None:
                os.environ.pop("LLAMA_CPP_BASE_URL", None)
            else:
                os.environ["LLAMA_CPP_BASE_URL"] = old_base_url


if __name__ == "__main__":
    unittest.main()
