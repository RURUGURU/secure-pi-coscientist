from __future__ import annotations

import http.client
import json
import os
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from pi_agent.worker.auth import is_client_allowed, parse_allowed_clients
from pi_agent.worker.server import make_worker_handler


class SecureWorkerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.token = "worker-test-token"
        self.dataset_manifests: dict[str, Path] = {}
        self.metrics_files: dict[str, Path] = {}
        self.server = ThreadingHTTPServer(
            ("127.0.0.1", 0),
            make_worker_handler(
                token=self.token,
                allowed_clients={"127.0.0.1"},
                dataset_manifests=self.dataset_manifests,
                metrics_files=self.metrics_files,
            ),
        )
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.host, self.port = self.server.server_address

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)

    def test_allowed_clients_normalizes_ipv4_mapped_loopback(self) -> None:
        allowed = parse_allowed_clients("127.0.0.1,::1")

        self.assertTrue(is_client_allowed("::ffff:127.0.0.1", allowed))

    def _request(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | None = None,
        token: str | None = None,
    ) -> tuple[int, dict[str, Any]]:
        headers = {"Content-Type": "application/json"}
        if token is not None:
            headers["Authorization"] = f"Bearer {token}"
        raw_body = json.dumps(body).encode("utf-8") if body is not None else None
        conn = http.client.HTTPConnection(self.host, self.port, timeout=10)
        try:
            conn.request(method, path, body=raw_body, headers=headers)
            response = conn.getresponse()
            payload = json.loads(response.read().decode("utf-8"))
            return response.status, payload
        finally:
            conn.close()

    def test_repeated_auth_failures_trigger_lockout(self) -> None:
        keys = ("PI_AGENT_AUTH_MAX_FAILURES", "PI_AGENT_AUTH_LOCKOUT_SECONDS")
        old = {key: os.environ.get(key) for key in keys}
        os.environ["PI_AGENT_AUTH_MAX_FAILURES"] = "3"
        os.environ["PI_AGENT_AUTH_LOCKOUT_SECONDS"] = "60"
        try:
            for _ in range(3):
                status, _ = self._request("POST", "/api/worker/step", {"command": "analyze_data"}, token="wrong")
                self.assertEqual(401, status)
            # Locked out: even the correct token now gets 429, not 401.
            status, payload = self._request("POST", "/api/worker/step", {"command": "analyze_data"}, token=self.token)
            self.assertEqual(429, status)
            self.assertEqual("too_many_auth_failures", payload["error"])
        finally:
            for key, value in old.items():
                if value is None:
                    os.environ.pop(key, None)
                else:
                    os.environ[key] = value

    def test_health_does_not_require_token_or_expose_private_state(self) -> None:
        status, payload = self._request("GET", "/api/health")

        self.assertEqual(200, status)
        self.assertEqual("ok", payload["status"])
        self.assertIn("analyze_data", payload["commands"])
        self.assertIn("analyze_subgroup_metrics", payload["commands"])
        self.assertEqual(len(payload["commands"]), payload["command_count"])
        self.assertIn("worker_version", payload)
        self.assertEqual(0, payload["registry"]["dataset_manifest_count"])
        self.assertIn("llm", payload)
        self.assertIn("gpu", payload)
        self.assertNotIn(self.token, str(payload))
        self.assertNotIn("manifest_path", str(payload))

    def test_public_artifact_endpoint_requires_token_and_returns_validated_artifact(self) -> None:
        with TemporaryDirectory() as temp_dir:
            artifact_path = Path(temp_dir) / "public_report.json"
            artifact_path.write_text(
                json.dumps(
                    {
                        "status": "ok",
                        "report_id": "pub-report-abc123",
                        "summary": "Aggregate public report only.",
                    }
                ),
                encoding="utf-8",
            )
            server = ThreadingHTTPServer(
                ("127.0.0.1", 0),
                make_worker_handler(
                    token=self.token,
                    allowed_clients={"127.0.0.1"},
                    public_artifacts={"pub-report-abc123": artifact_path},
                ),
            )
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            host, port = server.server_address
            try:
                conn = http.client.HTTPConnection(host, port, timeout=10)
                conn.request("GET", "/api/artifacts/pub-report-abc123")
                missing_token_response = conn.getresponse()
                missing_token_payload = json.loads(missing_token_response.read().decode("utf-8"))
                conn.close()

                conn = http.client.HTTPConnection(host, port, timeout=10)
                conn.request(
                    "GET",
                    "/api/artifacts/pub-report-abc123",
                    headers={"Authorization": f"Bearer {self.token}"},
                )
                response = conn.getresponse()
                payload = json.loads(response.read().decode("utf-8"))
                conn.close()

                self.assertEqual(401, missing_token_response.status)
                self.assertEqual("unauthorized", missing_token_payload["error"])
                self.assertEqual(200, response.status)
                self.assertEqual("ok", payload["status"])
                self.assertEqual("pub-report-abc123", payload["artifact_id"])
                self.assertEqual("Aggregate public report only.", payload["artifact"]["summary"])
                self.assertNotIn(temp_dir, str(payload))
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=5)

    def test_public_artifact_endpoint_rejects_path_traversal_id(self) -> None:
        status, payload = self._request(
            "GET",
            "/api/artifacts/%2e%2e/private",
            token=self.token,
        )

        self.assertEqual(400, status)
        self.assertEqual("invalid_artifact_id", payload["error"])

    def test_public_artifact_endpoint_rejects_private_like_artifact_id(self) -> None:
        with TemporaryDirectory() as temp_dir:
            artifact_path = Path(temp_dir) / "public_report.json"
            artifact_path.write_text(
                json.dumps({"status": "ok", "summary": "Aggregate public report only."}),
                encoding="utf-8",
            )
            server = ThreadingHTTPServer(
                ("127.0.0.1", 0),
                make_worker_handler(
                    token=self.token,
                    allowed_clients={"127.0.0.1"},
                    public_artifacts={"private-artifact-123": artifact_path},
                ),
            )
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            host, port = server.server_address
            try:
                conn = http.client.HTTPConnection(host, port, timeout=10)
                conn.request(
                    "GET",
                    "/api/artifacts/private-artifact-123",
                    headers={"Authorization": f"Bearer {self.token}"},
                )
                response = conn.getresponse()
                payload = json.loads(response.read().decode("utf-8"))
                conn.close()

                self.assertEqual(400, response.status)
                self.assertEqual("invalid_artifact_id", payload["error"])
                self.assertNotIn("private-artifact-123", str(payload))
                self.assertNotIn(temp_dir, str(payload))
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=5)

    def test_public_artifact_endpoint_rejects_sensitive_artifact_without_echoing_it(self) -> None:
        with TemporaryDirectory() as temp_dir:
            artifact_path = Path(temp_dir) / "bad_report.json"
            artifact_path.write_text('{"summary":"patient_id: P12345 at /data/fundus/a.png"}', encoding="utf-8")
            server = ThreadingHTTPServer(
                ("127.0.0.1", 0),
                make_worker_handler(
                    token=self.token,
                    allowed_clients={"127.0.0.1"},
                    public_artifacts={"pub-report-bad": artifact_path},
                ),
            )
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            host, port = server.server_address
            try:
                conn = http.client.HTTPConnection(host, port, timeout=10)
                conn.request(
                    "GET",
                    "/api/artifacts/pub-report-bad",
                    headers={"Authorization": f"Bearer {self.token}"},
                )
                response = conn.getresponse()
                payload = json.loads(response.read().decode("utf-8"))
                conn.close()

                self.assertEqual(400, response.status)
                self.assertEqual("public_payload_rejected", payload["error"])
                self.assertNotIn("P12345", str(payload))
                self.assertNotIn("/data/fundus", str(payload))
                self.assertNotIn(temp_dir, str(payload))
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=5)

    def test_worker_step_rejects_missing_and_wrong_token(self) -> None:
        request = {"command": "analyze_data", "payload": {}}

        missing_status, missing_payload = self._request("POST", "/api/worker/step", request)
        wrong_status, wrong_payload = self._request("POST", "/api/worker/step", request, token="wrong")

        self.assertEqual(401, missing_status)
        self.assertEqual("unauthorized", missing_payload["error"])
        self.assertEqual(401, wrong_status)
        self.assertEqual("unauthorized", wrong_payload["error"])

    def test_worker_step_rejects_non_allowlisted_client(self) -> None:
        server = ThreadingHTTPServer(
            ("127.0.0.1", 0),
            make_worker_handler(token=self.token, allowed_clients={"192.0.2.10"}),
        )
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        host, port = server.server_address
        conn = http.client.HTTPConnection(host, port, timeout=10)
        try:
            conn.request(
                "POST",
                "/api/worker/step",
                body=b'{"command":"analyze_data","payload":{}}',
                headers={"Content-Type": "application/json", "Authorization": f"Bearer {self.token}"},
            )
            response = conn.getresponse()
            payload = json.loads(response.read().decode("utf-8"))
            self.assertEqual(403, response.status)
            self.assertEqual("client_not_allowed", payload["error"])
        finally:
            conn.close()
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)

    def test_unknown_command_is_rejected_before_dispatch(self) -> None:
        status, payload = self._request(
            "POST",
            "/api/worker/step",
            {"command": "shell", "payload": {}},
            token=self.token,
        )

        self.assertEqual(400, status)
        self.assertEqual("failed", payload["status"])
        self.assertEqual("unknown_worker_command", payload["error"])

    def test_analyze_data_runs_without_llama_cpp_and_releases_public_card(self) -> None:
        old_base_url = os.environ.get("LLAMA_CPP_BASE_URL")
        os.environ["LLAMA_CPP_BASE_URL"] = "http://127.0.0.1:9"
        try:
            with TemporaryDirectory() as temp_dir:
                manifest = Path(temp_dir) / "manifest.csv"
                manifest.write_text(
                    "patient_id,image_path,image_hash,split,label\n"
                    "P12345,/data/fundus/P12345.png,h1,train,0\n"
                    "P99999,/data/fundus/P99999.png,h2,val,1\n",
                    encoding="utf-8",
                )
                self.dataset_manifests["synthetic-demo"] = manifest

                status, payload = self._request(
                    "POST",
                    "/api/worker/step",
                    {"command": "analyze_data", "payload": {"manifest_id": "synthetic-demo"}},
                    token=self.token,
                )

                self.assertEqual(200, status)
                self.assertEqual("ok", payload["status"])
                self.assertEqual("analyze_data", payload["command"])
                self.assertEqual("DataAnalysisCard", payload["public_output_type"])
                self.assertEqual("suppressed", payload["public_card"]["metrics"]["n_rows"])
                self.assertTrue(payload["public_card"]["suppression_applied"])
                self.assertNotIn("P12345", str(payload))
                self.assertNotIn("/data/fundus", str(payload))
                self.assertNotIn(temp_dir, str(payload))
        finally:
            if old_base_url is None:
                os.environ.pop("LLAMA_CPP_BASE_URL", None)
            else:
                os.environ["LLAMA_CPP_BASE_URL"] = old_base_url

    def test_analyze_data_preflight_blocks_split_leakage_without_exposing_rows(self) -> None:
        with TemporaryDirectory() as temp_dir:
            manifest = Path(temp_dir) / "manifest.csv"
            manifest.write_text(
                "patient_id,image_path,image_hash,split,label\n"
                "P12345,/data/fundus/a.png,h1,train,0\n"
                "P12345,/data/fundus/b.png,h2,val,1\n",
                encoding="utf-8",
            )
            self.dataset_manifests["leaky-demo"] = manifest

            status, payload = self._request(
                "POST",
                "/api/worker/step",
                {"command": "analyze_data", "payload": {"manifest_id": "leaky-demo"}},
                token=self.token,
            )

            self.assertEqual(200, status)
            self.assertEqual("blocked", payload["status"])
            self.assertEqual("dataset_preflight", payload["public_card"]["analysis_type"])
            self.assertEqual("suppressed", payload["public_card"]["metrics"]["overlap_patient_count"])
            self.assertTrue(payload["public_card"]["suppression_applied"])
            self.assertNotIn("P12345", str(payload))
            self.assertNotIn("/data/fundus", str(payload))
            self.assertNotIn(temp_dir, str(payload))

    def test_check_split_leakage_runs_through_worker_without_exposing_ids(self) -> None:
        with TemporaryDirectory() as temp_dir:
            manifest = Path(temp_dir) / "manifest.csv"
            manifest.write_text(
                "patient_id,image_path,image_hash,split,label\n"
                "P12345,/data/fundus/a.png,h-shared,train,0\n"
                "P99999,/data/fundus/b.png,h-shared,test,1\n",
                encoding="utf-8",
            )
            self.dataset_manifests["duplicate-demo"] = manifest

            status, payload = self._request(
                "POST",
                "/api/worker/step",
                {"command": "check_split_leakage", "payload": {"manifest_id": "duplicate-demo"}},
                token=self.token,
            )

            self.assertEqual(200, status)
            self.assertEqual("needs_review", payload["status"])
            self.assertEqual("split_leakage", payload["public_card"]["analysis_type"])
            self.assertEqual("suppressed", payload["public_card"]["metrics"]["cross_split_duplicate_hash_count"])
            self.assertTrue(payload["public_card"]["suppression_applied"])
            self.assertNotIn("P12345", str(payload))
            self.assertNotIn("h-shared", str(payload))
            self.assertNotIn("/data/fundus", str(payload))
            self.assertNotIn(temp_dir, str(payload))

    def test_analyze_metrics_runs_through_worker_with_metrics_id_only(self) -> None:
        with TemporaryDirectory() as temp_dir:
            metrics_path = Path(temp_dir) / "metrics.json"
            metrics_path.write_text('{"auc": 0.731, "accuracy": 0.81}', encoding="utf-8")
            self.metrics_files["baseline-metrics"] = metrics_path

            status, payload = self._request(
                "POST",
                "/api/worker/step",
                {"command": "analyze_metrics", "payload": {"metrics_id": "baseline-metrics"}},
                token=self.token,
            )

            self.assertEqual(200, status)
            self.assertEqual("ok", payload["status"])
            self.assertEqual("metric_analysis", payload["public_card"]["analysis_type"])
            self.assertEqual(0.731, payload["public_card"]["metrics"]["auc"])
            self.assertIn("missing metric: sensitivity", payload["public_card"]["caveats"])
            self.assertNotIn(temp_dir, str(payload))
            self.assertNotIn("metrics_path", str(payload))

    def test_analyze_metrics_releases_only_finite_numeric_values(self) -> None:
        with TemporaryDirectory() as temp_dir:
            metrics_path = Path(temp_dir) / "metrics.json"
            metrics_path.write_text(
                '{"auc": "not measured", "accuracy": NaN, "sensitivity": true, "specificity": 0.82}',
                encoding="utf-8",
            )
            self.metrics_files["invalid-metrics"] = metrics_path

            status, payload = self._request(
                "POST",
                "/api/worker/step",
                {"command": "analyze_metrics", "payload": {"metrics_id": "invalid-metrics"}},
                token=self.token,
            )

            self.assertEqual(200, status)
            self.assertEqual("needs_review", payload["status"])
            self.assertEqual({"specificity": 0.82}, payload["public_card"]["metrics"])
            self.assertIn("invalid metric value: auc", payload["public_card"]["caveats"])
            self.assertIn("invalid metric value: accuracy", payload["public_card"]["caveats"])
            self.assertIn("invalid metric value: sensitivity", payload["public_card"]["caveats"])
            self.assertNotIn("not measured", str(payload))
            self.assertNotIn("NaN", str(payload))
            self.assertNotIn(temp_dir, str(payload))

    def test_analyze_subgroup_metrics_runs_through_worker_with_metrics_id_only(self) -> None:
        with TemporaryDirectory() as temp_dir:
            metrics_path = Path(temp_dir) / "metrics.json"
            metrics_path.write_text(
                '{"subgroups":[{"group":"camera_a","n":20,"auc":0.74},'
                '{"group":"camera_b","n":18,"auc":0.70}]}',
                encoding="utf-8",
            )
            self.metrics_files["baseline-metrics"] = metrics_path

            status, payload = self._request(
                "POST",
                "/api/worker/step",
                {"command": "analyze_subgroup_metrics", "payload": {"metrics_id": "baseline-metrics"}},
                token=self.token,
            )

            self.assertEqual(200, status)
            self.assertEqual("ok", payload["status"])
            self.assertEqual("subgroup_metric_analysis", payload["public_card"]["analysis_type"])
            self.assertEqual(0.04, payload["public_card"]["metrics"]["auc_max_gap"])
            self.assertNotIn("metrics_path", str(payload))
            self.assertNotIn(temp_dir, str(payload))

    def test_analyze_class_balance_runs_through_worker_with_manifest_id_only(self) -> None:
        manifest = Path(__file__).resolve().parents[1] / "examples" / "public_retinamnist_manifest.csv"
        self.dataset_manifests["retinamnist-public"] = manifest

        status, payload = self._request(
            "POST",
            "/api/worker/step",
            {"command": "analyze_class_balance", "payload": {"manifest_id": "retinamnist-public"}},
            token=self.token,
        )

        self.assertEqual(200, status)
        self.assertEqual("ok", payload["status"])
        self.assertEqual("class_balance", payload["public_card"]["analysis_type"])
        self.assertEqual(7.8, payload["public_card"]["metrics"]["class_imbalance_ratio"])
        self.assertNotIn("retinamnist-train-000000", str(payload))
        self.assertNotIn("medmnist://", str(payload))
        self.assertNotIn(str(manifest), str(payload))

    def test_draft_model_card_runs_through_worker_with_registry_ids_only(self) -> None:
        with TemporaryDirectory() as temp_dir:
            manifest = Path(__file__).resolve().parents[1] / "examples" / "public_retinamnist_manifest.csv"
            metrics_path = Path(temp_dir) / "metrics.json"
            metrics_path.write_text(
                '{"auc": 0.731, "accuracy": 0.81, "sensitivity": 0.76, "specificity": 0.84}',
                encoding="utf-8",
            )
            self.dataset_manifests["retinamnist-public"] = manifest
            self.metrics_files["baseline-metrics"] = metrics_path

            status, payload = self._request(
                "POST",
                "/api/worker/step",
                {
                    "command": "draft_model_card",
                    "payload": {"manifest_id": "retinamnist-public", "metrics_id": "baseline-metrics"},
                },
                token=self.token,
            )

            self.assertEqual(200, status)
            self.assertEqual("ok", payload["status"])
            self.assertEqual("model_card_summary", payload["public_card"]["analysis_type"])
            self.assertEqual(0.731, payload["public_card"]["metrics"]["auc"])
            self.assertNotIn("metrics_path", str(payload))
            self.assertNotIn("manifest_path", str(payload))
            self.assertNotIn(temp_dir, str(payload))
            self.assertNotIn("medmnist://", str(payload))

    def test_all_deterministic_data_commands_run_when_llama_cpp_is_unavailable(self) -> None:
        old_base_url = os.environ.get("LLAMA_CPP_BASE_URL")
        os.environ["LLAMA_CPP_BASE_URL"] = "http://127.0.0.1:9"
        try:
            with TemporaryDirectory() as temp_dir:
                manifest = Path(temp_dir) / "manifest.csv"
                manifest.write_text(
                    "patient_id,image_path,image_hash,split,label\n"
                    "P10001,/data/fundus/a.png,h1,train,0\n"
                    "P10002,/data/fundus/b.png,h2,train,0\n"
                    "P10003,/data/fundus/c.png,h3,train,0\n"
                    "P10004,/data/fundus/d.png,h4,train,1\n"
                    "P10005,/data/fundus/e.png,h5,train,1\n",
                    encoding="utf-8",
                )
                metrics_path = Path(temp_dir) / "metrics.json"
                metrics_path.write_text('{"auc": 0.731, "accuracy": 0.81}', encoding="utf-8")
                self.dataset_manifests["deterministic-demo"] = manifest
                self.metrics_files["deterministic-metrics"] = metrics_path

                cases = [
                    ("analyze_data", {"manifest_id": "deterministic-demo"}),
                    ("check_split_leakage", {"manifest_id": "deterministic-demo"}),
                    ("analyze_metrics", {"metrics_id": "deterministic-metrics"}),
                    ("analyze_subgroup_metrics", {"metrics_id": "deterministic-metrics"}),
                    ("analyze_errors", {"false_positive_count": 8, "false_negative_count": 6}),
                    ("analyze_class_balance", {"manifest_id": "deterministic-demo"}),
                    (
                        "draft_model_card",
                        {"manifest_id": "deterministic-demo", "metrics_id": "deterministic-metrics"},
                    ),
                ]
                for command, payload_body in cases:
                    with self.subTest(command=command):
                        status, payload = self._request(
                            "POST",
                            "/api/worker/step",
                            {"command": command, "payload": payload_body},
                            token=self.token,
                        )
                        self.assertEqual(200, status)
                        self.assertIn(payload["status"], {"ok", "needs_review"})
                        self.assertEqual(command, payload["command"])
                        self.assertEqual("DataAnalysisCard", payload["public_output_type"])
                        self.assertNotIn("llama_cpp_unavailable", str(payload))
                        self.assertNotIn("/data/fundus", str(payload))
                        self.assertNotIn(temp_dir, str(payload))
        finally:
            if old_base_url is None:
                os.environ.pop("LLAMA_CPP_BASE_URL", None)
            else:
                os.environ["LLAMA_CPP_BASE_URL"] = old_base_url

    def test_analyze_errors_runs_through_worker_with_small_cell_suppression(self) -> None:
        status, payload = self._request(
            "POST",
            "/api/worker/step",
            {
                "command": "analyze_errors",
                "payload": {
                    "false_positive_count": 8,
                    "false_negative_count": 3,
                    "suppress_below": 5,
                },
            },
            token=self.token,
        )

        self.assertEqual(200, status)
        self.assertEqual("ok", payload["status"])
        self.assertEqual("error_analysis", payload["public_card"]["analysis_type"])
        self.assertTrue(payload["public_card"]["suppression_applied"])
        self.assertEqual({}, payload["public_card"]["metrics"])
        self.assertNotIn("3", str(payload["public_card"]))
        self.assertNotIn("false_negative_count", str(payload["public_card"]))

    def test_analyze_errors_does_not_allow_caller_to_lower_suppression_threshold(self) -> None:
        status, payload = self._request(
            "POST",
            "/api/worker/step",
            {
                "command": "analyze_errors",
                "payload": {
                    "false_positive_count": 8,
                    "false_negative_count": 3,
                    "suppress_below": 1,
                },
            },
            token=self.token,
        )

        self.assertEqual(200, status)
        self.assertEqual("ok", payload["status"])
        self.assertTrue(payload["public_card"]["suppression_applied"])
        self.assertEqual({}, payload["public_card"]["metrics"])
        self.assertIn({"error_type": "suppressed", "n": "suppressed"}, payload["public_card"]["tables"][0]["rows"])
        self.assertNotIn("3", str(payload["public_card"]))
        self.assertNotIn("11", str(payload["public_card"]))

    def test_finalize_report_returns_public_report_from_validated_cards(self) -> None:
        status, payload = self._request(
            "POST",
            "/api/worker/step",
            {
                "command": "finalize_report",
                "payload": {
                    "title": "Fundus preflight report",
                    "cards": [
                        {
                            "card_id": "dataset-preflight",
                            "title": "Dataset preflight",
                            "analysis_type": "dataset_preflight",
                            "status": "ok",
                            "summary": "Dataset preflight passed inventory, quality, and leakage checks.",
                            "metrics": {"n_rows": 10},
                            "tables": [
                                {
                                    "name": "split_counts",
                                    "rows": [{"split": "suppressed", "n": "suppressed"}],
                                }
                            ],
                            "caveats": ["Small cells are suppressed before release."],
                            "suppression_applied": True,
                        }
                    ],
                },
            },
            token=self.token,
        )

        self.assertEqual(200, status)
        self.assertEqual("ok", payload["status"])
        self.assertEqual("finalize_report", payload["command"])
        self.assertEqual("PublicReportCard", payload["public_output_type"])
        self.assertEqual(["dataset-preflight"], payload["public_report"]["source_card_ids"])
        self.assertEqual("split_counts", payload["public_report"]["charts"][0]["table_name"])
        self.assertNotIn("/data/fundus", str(payload))
        self.assertNotIn("patient_id", str(payload))

    def test_finalize_report_includes_released_llm_public_events(self) -> None:
        status, payload = self._request(
            "POST",
            "/api/worker/step",
            {
                "command": "finalize_report",
                "payload": {
                    "title": "Fundus co-scientist report",
                    "cards": [
                        {
                            "card_id": "dataset-preflight",
                            "title": "Dataset preflight",
                            "analysis_type": "dataset_preflight",
                            "status": "ok",
                            "summary": "Dataset preflight passed aggregate checks.",
                            "metrics": {"n_rows": 10},
                            "tables": [],
                            "caveats": [],
                            "suppression_applied": False,
                        }
                    ],
                    "events": [
                        {
                            "event_id": "goal-abc123def456-event-000007",
                            "event_type": "llm_public_event",
                            "public_payload": {
                                "step_id": "step-abc123def456",
                                "command": "propose_hypothesis",
                                "public_event": {
                                    "text": "Hypothesis: tune aggregate augmentation after dataset preflight."
                                },
                            },
                        }
                    ],
                },
            },
            token=self.token,
        )

        self.assertEqual(200, status)
        self.assertEqual("ok", payload["status"])
        sections = payload["public_report"]["sections"]
        self.assertTrue(
            any(
                section.get("section_type") == "llm_public_event"
                and section.get("summary") == "Hypothesis: tune aggregate augmentation after dataset preflight."
                for section in sections
            )
        )
        self.assertIn("1 public event", payload["public_report"]["summary"])
        self.assertNotIn("patient_id", str(payload))
        self.assertNotIn("/data/", str(payload))

    def test_finalize_report_rejects_non_ok_card_without_echoing_detail(self) -> None:
        for card_status in ("needs_review", "blocked", "failed"):
            with self.subTest(card_status=card_status):
                status, payload = self._request(
                    "POST",
                    "/api/worker/step",
                    {
                        "command": "finalize_report",
                        "payload": {
                            "title": "Premature report",
                            "cards": [
                                {
                                    "card_id": "dataset-preflight",
                                    "title": "Dataset preflight",
                                    "analysis_type": "dataset_preflight",
                                    "status": card_status,
                                    "summary": "Dataset preflight is not ready for final reporting.",
                                    "metrics": {"n_rows": 10},
                                    "tables": [],
                                    "caveats": ["Do not release raw detail from non-ready evidence."],
                                    "suppression_applied": False,
                                }
                            ],
                        },
                    },
                    token=self.token,
                )

                self.assertEqual(400, status)
                self.assertEqual("failed", payload["status"])
                self.assertEqual("report_evidence_not_ready", payload["error"])
                self.assertNotIn("Dataset preflight", str(payload))
                self.assertNotIn("not ready for final reporting", str(payload))
                self.assertNotIn("patient_id", str(payload))

    def test_finalize_report_accepts_acknowledged_needs_review_card(self) -> None:
        status, payload = self._request(
            "POST",
            "/api/worker/step",
            {
                "command": "finalize_report",
                "payload": {
                    "title": "Acknowledged caveat report",
                    "cards": [
                        {
                            "source_event_id": "goal-abc123def456-event-000004",
                            "card_id": "dataset-preflight",
                            "title": "Dataset preflight",
                            "analysis_type": "dataset_preflight",
                            "status": "needs_review",
                            "summary": "Aggregate duplicate-hash caveat was reviewed by the operator.",
                            "metrics": {"n_rows": 10, "cross_split_duplicate_hash_count": "suppressed"},
                            "tables": [],
                            "caveats": ["Operator acknowledged the aggregate review caveat."],
                            "suppression_applied": True,
                        }
                    ],
                    "events": [
                        {
                            "event_id": "goal-abc123def456-event-000005",
                            "event_type": "data_preflight_review_acknowledged",
                            "public_payload": {
                                "preflight_event_id": "goal-abc123def456-event-000004",
                                "preflight_status": "needs_review",
                                "reason": "operator reviewed aggregate duplicate-hash caveat",
                            },
                        }
                    ],
                },
            },
            token=self.token,
        )

        self.assertEqual(200, status)
        self.assertEqual("ok", payload["status"])
        self.assertEqual("PublicReportCard", payload["public_output_type"])
        self.assertTrue(
            any(
                section.get("section_type") == "data_preflight_review_acknowledged"
                for section in payload["public_report"]["sections"]
            )
        )
        self.assertNotIn("patient_id", str(payload))
        self.assertNotIn("/data/", str(payload))

    def test_finalize_report_rejects_sensitive_public_card_without_echoing_it(self) -> None:
        status, payload = self._request(
            "POST",
            "/api/worker/step",
            {
                "command": "finalize_report",
                "payload": {
                    "title": "Bad report",
                    "cards": [
                        {
                            "card_id": "bad-card",
                            "title": "Bad card",
                            "analysis_type": "dataset_preflight",
                            "status": "ok",
                            "summary": "patient_id: P12345 at /data/fundus/a.png",
                        }
                    ],
                },
            },
            token=self.token,
        )

        self.assertEqual(400, status)
        self.assertEqual("failed", payload["status"])
        self.assertEqual("public_payload_rejected", payload["error"])
        self.assertNotIn("P12345", str(payload))
        self.assertNotIn("/data/fundus", str(payload))

    def test_finalize_report_rejects_row_level_table_without_echoing_it(self) -> None:
        status, payload = self._request(
            "POST",
            "/api/worker/step",
            {
                "command": "finalize_report",
                "payload": {
                    "title": "Bad row-level report",
                    "cards": [
                        {
                            "card_id": "bad-row-card",
                            "title": "Bad row-level table",
                            "analysis_type": "error_analysis",
                            "status": "ok",
                            "summary": "Looks aggregate but includes per-case score rows.",
                            "metrics": {},
                            "tables": [
                                {
                                    "name": "case_scores",
                                    "rows": [
                                        {"case": "001", "score": 0.91},
                                        {"case": "002", "score": 0.87},
                                    ],
                                }
                            ],
                            "caveats": [],
                            "suppression_applied": False,
                        }
                    ],
                },
            },
            token=self.token,
        )

        self.assertEqual(400, status)
        self.assertEqual("failed", payload["status"])
        self.assertEqual("public_payload_rejected", payload["error"])
        self.assertNotIn("001", str(payload))
        self.assertNotIn("case_scores", str(payload))

    def test_finalize_report_blocks_cross_card_small_cell_reconstruction(self) -> None:
        status, payload = self._request(
            "POST",
            "/api/worker/step",
            {
                "command": "finalize_report",
                "payload": {
                    "title": "Bad complement report",
                    "cards": [
                        {
                            "card_id": "dataset-total",
                            "title": "Dataset total",
                            "analysis_type": "inventory",
                            "status": "ok",
                            "summary": "Dataset total count passed public threshold.",
                            "metrics": {"n_rows": 10},
                            "tables": [],
                            "caveats": [],
                            "suppression_applied": False,
                        },
                        {
                            "card_id": "split-visible-plus-hidden",
                            "title": "Split counts",
                            "analysis_type": "inventory",
                            "status": "ok",
                            "summary": "One split was suppressed.",
                            "metrics": {},
                            "tables": [
                                {
                                    "name": "split_counts",
                                    "rows": [
                                        {"split": "train", "n": 7},
                                        {"split": "suppressed", "n": "suppressed"},
                                    ],
                                }
                            ],
                            "caveats": ["Small cells are suppressed before release."],
                            "suppression_applied": True,
                        },
                    ],
                },
            },
            token=self.token,
        )

        self.assertEqual(400, status)
        self.assertEqual("failed", payload["status"])
        self.assertEqual("public_payload_rejected", payload["error"])
        self.assertNotIn("split-visible-plus-hidden", str(payload))
        self.assertNotIn("7", str(payload))

    def test_sensitive_metric_payload_is_rejected_without_leaking_value(self) -> None:
        with TemporaryDirectory() as temp_dir:
            metrics_path = Path(temp_dir) / "metrics.json"
            metrics_path.write_text('{"auc": "patient_id: P12345"}', encoding="utf-8")
            self.metrics_files["sensitive-metrics"] = metrics_path

            status, payload = self._request(
                "POST",
                "/api/worker/step",
                {"command": "analyze_metrics", "payload": {"metrics_id": "sensitive-metrics"}},
                token=self.token,
            )

            self.assertEqual(400, status)
            self.assertEqual("failed", payload["status"])
            self.assertEqual("public_payload_rejected", payload["error"])
            self.assertNotIn("P12345", str(payload))
            self.assertNotIn("patient_id", str(payload))
            self.assertNotIn(temp_dir, str(payload))

    def test_worker_rejects_private_manifest_path_from_pc1_payload(self) -> None:
        status, payload = self._request(
            "POST",
            "/api/worker/step",
            {
                "command": "analyze_data",
                "payload": {"manifest_path": "/data/fundus/private_manifest.csv"},
            },
            token=self.token,
        )

        self.assertEqual(400, status)
        self.assertEqual("failed", payload["status"])
        self.assertEqual("private_locator_not_allowed", payload["error"])
        self.assertNotIn("/data/fundus", str(payload))

    def test_worker_rejects_private_extra_payload_from_pc1_payload(self) -> None:
        with TemporaryDirectory() as temp_dir:
            manifest = Path(temp_dir) / "manifest.csv"
            manifest.write_text(
                "patient_id,image_path,image_hash,split,label\n"
                "P10001,/data/fundus/a.png,h1,train,0\n",
                encoding="utf-8",
            )
            self.dataset_manifests["synthetic-demo"] = manifest

            status, payload = self._request(
                "POST",
                "/api/worker/step",
                {
                    "command": "analyze_data",
                    "payload": {
                        "manifest_id": "synthetic-demo",
                        "debug_path": "/data/fundus/private_manifest.csv",
                        "note": "patient_id: P12345",
                    },
                },
                token=self.token,
            )

        self.assertEqual(400, status)
        self.assertEqual("failed", payload["status"])
        self.assertEqual("public_payload_rejected", payload["error"])
        self.assertNotIn("/data/fundus", str(payload))
        self.assertNotIn("P12345", str(payload))
        self.assertNotIn("patient_id", str(payload))

    def test_llm_command_waits_when_llama_cpp_unavailable(self) -> None:
        old_base_url = os.environ.get("LLAMA_CPP_BASE_URL")
        os.environ["LLAMA_CPP_BASE_URL"] = "http://127.0.0.1:9"
        try:
            status, payload = self._request(
                "POST",
                "/api/worker/step",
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
                token=self.token,
            )

            self.assertEqual(200, status)
            self.assertEqual("waiting_for_llm", payload["status"])
            self.assertEqual("propose_hypothesis", payload["command"])
            self.assertIn("llama_cpp_unavailable", payload["error"])
        finally:
            if old_base_url is None:
                os.environ.pop("LLAMA_CPP_BASE_URL", None)
            else:
                os.environ["LLAMA_CPP_BASE_URL"] = old_base_url

    def test_non_loopback_llm_endpoint_is_rejected_by_default(self) -> None:
        old_base_url = os.environ.get("LLAMA_CPP_BASE_URL")
        os.environ["LLAMA_CPP_BASE_URL"] = "http://192.0.2.10:8080"
        try:
            status, payload = self._request(
                "POST",
                "/api/worker/step",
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
                token=self.token,
            )

            self.assertEqual(200, status)
            self.assertEqual("waiting_for_llm", payload["status"])
            self.assertIn("non_loopback_llama_cpp_blocked", payload["error"])
        finally:
            if old_base_url is None:
                os.environ.pop("LLAMA_CPP_BASE_URL", None)
            else:
                os.environ["LLAMA_CPP_BASE_URL"] = old_base_url


if __name__ == "__main__":
    unittest.main()
