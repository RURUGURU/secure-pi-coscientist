from __future__ import annotations

import json
import os
import ipaddress
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

from pi_agent.audit import audit
from pi_agent.ratelimit import AuthThrottle
from pi_agent.tls import maybe_wrap_server_socket
from pi_agent.addons.class_balance import ClassBalanceAddon
from pi_agent.addons.dataset_preflight import DatasetPreflightAddon
from pi_agent.addons.error_analysis import ErrorAnalysisAddon
from pi_agent.addons.metric_analysis import MetricAnalysisAddon
from pi_agent.addons.model_card_summary import ModelCardSummaryAddon
from pi_agent.addons.report_finalizer import ReportFinalizerAddon, ReportFinalizerError
from pi_agent.addons.split_leakage import SplitLeakageAddon
from pi_agent.addons.subgroup_metrics import SubgroupMetricAddon
from pi_agent.contracts.release import PublicReleaseError, is_public_artifact_id, validate_public_payload
from pi_agent.llm.base import LLMBackendError, LLMRequest
from pi_agent.llm.factory import resolve_backend
from pi_agent.worker.auth import is_authorized, is_client_allowed, parse_allowed_clients
from pi_agent.worker.commands import get_command_spec, list_command_specs
from pi_agent.worker.evidence import EvidenceError, require_evidence_bundle


class WorkerInputError(ValueError):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


# [SECURITY][Risk:Medium][Scope:request_dos]
# Hard ceiling on the PC1->PC2 request body. Worker commands carry small JSON
# (ids, public evidence refs). A larger body, a negative Content-Length, or a
# non-numeric header is rejected before it is read into memory.
MAX_REQUEST_BODY_BYTES = 5_000_000


def validated_content_length(raw_value: str | None, *, limit: int = MAX_REQUEST_BODY_BYTES) -> int:
    try:
        length = int(raw_value or "0")
    except (TypeError, ValueError):
        raise ValueError("invalid_content_length")
    if length < 0:
        raise ValueError("invalid_content_length")
    if length > limit:
        raise ValueError("request_body_too_large")
    return length


def _json_bytes(payload: dict[str, Any]) -> bytes:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")


def _load_public_artifact(artifact_id: str, public_artifacts: dict[str, Path]) -> tuple[HTTPStatus, dict[str, Any]]:
    if not is_public_artifact_id(artifact_id):
        return HTTPStatus.BAD_REQUEST, {"status": "failed", "error": "invalid_artifact_id"}

    artifact_path = public_artifacts.get(artifact_id)
    if artifact_path is None:
        return HTTPStatus.NOT_FOUND, {"status": "failed", "error": "artifact_not_found", "artifact_id": artifact_id}

    try:
        payload = json.loads(artifact_path.read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            raise ValueError("artifact must be a JSON object")
        validate_public_payload(payload)
    except PublicReleaseError:
        return HTTPStatus.BAD_REQUEST, {"status": "failed", "error": "public_payload_rejected", "artifact_id": artifact_id}
    except (OSError, json.JSONDecodeError, ValueError):
        return HTTPStatus.BAD_REQUEST, {"status": "failed", "error": "artifact_unavailable", "artifact_id": artifact_id}

    return HTTPStatus.OK, {"status": "ok", "artifact_id": artifact_id, "artifact": payload}


def _endpoint_kind(url: str) -> str:
    parsed = urlparse(url.strip())
    host = parsed.hostname or ""
    if not host:
        return "not_configured"
    if host == "localhost":
        return "loopback"
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return "hostname"
    if address.is_loopback:
        return "loopback"
    if address.is_private:
        return "private"
    if address.is_global:
        return "public"
    return "non_global"


def _public_llm_status() -> dict[str, Any]:
    base_url = os.environ.get("LLAMA_CPP_BASE_URL", "").strip()
    return {
        "backend": "llama_cpp",
        "status": "configured" if base_url else "not_configured",
        "base_url_kind": _endpoint_kind(base_url) if base_url else "not_configured",
        "model_configured": bool(os.environ.get("LLAMA_CPP_MODEL", "").strip()),
    }


def _public_gpu_status() -> dict[str, str]:
    # [SECURITY][Risk:Minor][Scope:worker_health]
    # Health output gives an operator-level GPU hint without exposing device IDs,
    # hostnames, driver details, or command-line process metadata.
    if os.environ.get("NVIDIA_VISIBLE_DEVICES") or os.environ.get("CUDA_VISIBLE_DEVICES"):
        return {"status": "configured", "summary": "GPU runtime environment variables are present"}
    if os.environ.get("PI_AGENT_GPU_HINT"):
        return {"status": "configured", "summary": "PC2 operator reported GPU mode"}
    return {"status": "not_reported", "summary": "GPU status is not reported by the worker process"}


def _compact_public_text(value: str, *, max_chars: int = 420) -> str:
    return " ".join(value.split())[:max_chars].strip()


def _safe_public_llm_hypothesis(raw_model_text: str, command: str) -> tuple[str, str]:
    collapsed = " ".join(raw_model_text.split())
    if collapsed:
        try:
            # Validate the FULL model text BEFORE truncating for display, so a
            # length-thresholded sensitive pattern (e.g. MRN/accession) cannot be
            # split by truncation into a fragment that slips past the validator.
            validate_public_payload({"hypothesis": collapsed})
            return collapsed[:420].strip(), "validated_model_summary"
        except PublicReleaseError:
            pass
    return (
        f"Local LLM generated a {command} result, but its raw wording was withheld by the public release validator.",
        "withheld_by_public_release_validator",
    )


def _build_public_llm_step_result(command: str, raw_model_text: str, evidence_bundle: Any) -> dict[str, Any]:
    hypothesis, source = _safe_public_llm_hypothesis(raw_model_text, command)
    refs = [
        {
            "ref_id": ref.id,
            "ref_type": ref.type,
            "summary": ref.summary,
        }
        for ref in evidence_bundle.refs
    ]
    result = {
        "schema": "LLMStepResult.v1",
        "command": command,
        "hypothesis": hypothesis,
        "rationale": f"Grounded only on {len(refs)} released public evidence reference(s).",
        "next_step": "Operator should review this public result before approving any follow-up worker step.",
        "grounding_refs": refs,
        "raw_model_text_released": False,
        "public_text_source": source,
    }
    validate_public_payload(result)
    return result


def _resolve_private_payload(
    command: str,
    payload: dict[str, Any],
    *,
    dataset_manifests: dict[str, Path],
    metrics_files: dict[str, Path],
) -> dict[str, Any]:
    if "manifest_path" in payload or "metrics_path" in payload:
        raise WorkerInputError("private_locator_not_allowed")

    # [SECURITY][Risk:High][Scope:pc1_to_pc2_ingress]
    # PC2 must fail closed even if a buggy or compromised PC1 sends extra
    # PHI-like notes, local paths, tokens, or endpoints. The command dispatcher
    # only accepts public-safe IDs and public evidence before it resolves private
    # registry paths inside PC2.
    validate_public_payload(payload)

    if command in {"analyze_data", "check_split_leakage", "analyze_class_balance", "draft_model_card"}:
        manifest_id = str(payload.get("manifest_id", ""))
        if not manifest_id or manifest_id not in dataset_manifests:
            raise WorkerInputError("dataset_not_found")
        private_payload = dict(payload)
        private_payload["manifest_path"] = str(dataset_manifests[manifest_id])
        if command == "draft_model_card":
            metrics_id = str(payload.get("metrics_id", ""))
            if not metrics_id or metrics_id not in metrics_files:
                raise WorkerInputError("metrics_not_found")
            private_payload["metrics_path"] = str(metrics_files[metrics_id])
        return private_payload

    if command in {"analyze_metrics", "analyze_subgroup_metrics"}:
        metrics_id = str(payload.get("metrics_id", ""))
        if not metrics_id or metrics_id not in metrics_files:
            raise WorkerInputError("metrics_not_found")
        private_payload = dict(payload)
        private_payload["metrics_path"] = str(metrics_files[metrics_id])
        return private_payload

    return payload


def _run_data_command(
    command: str,
    payload: dict[str, Any],
    *,
    dataset_manifests: dict[str, Path],
    metrics_files: dict[str, Path],
) -> dict[str, Any]:
    private_payload = _resolve_private_payload(
        command,
        payload,
        dataset_manifests=dataset_manifests,
        metrics_files=metrics_files,
    )
    if command == "analyze_data":
        card = DatasetPreflightAddon().run(private_payload)
    elif command == "check_split_leakage":
        card = SplitLeakageAddon().run(private_payload)
    elif command == "analyze_metrics":
        card = MetricAnalysisAddon().run(private_payload)
    elif command == "analyze_subgroup_metrics":
        card = SubgroupMetricAddon().run(private_payload)
    elif command == "analyze_errors":
        card = ErrorAnalysisAddon().run(private_payload)
    elif command == "analyze_class_balance":
        card = ClassBalanceAddon().run(private_payload)
    elif command == "draft_model_card":
        card = ModelCardSummaryAddon().run(private_payload)
    elif command == "finalize_report":
        report = ReportFinalizerAddon().run(private_payload)
        return {
            "status": report.status,
            "command": command,
            "public_output_type": "PublicReportCard",
            "public_report": report.to_public_dict(),
        }
    else:
        return {"status": "failed", "error": "command_not_implemented", "command": command}

    return {
        "status": card.status,
        "command": command,
        "public_output_type": "DataAnalysisCard",
        "public_card": card.to_public_dict(),
    }


def _run_llm_command(command: str, payload: dict[str, Any], *, llm_backend: Any | None = None) -> dict[str, Any]:
    try:
        # [SECURITY][Risk:High][Scope:llm_prompt_boundary]
        # The local LLM prompt may include released evidence, but it must not be
        # a side channel for raw patient IDs, local paths, tokens, or endpoints
        # supplied by PC1.
        validate_public_payload(payload)
        evidence_bundle = require_evidence_bundle(payload)
        backend = llm_backend or resolve_backend("llama_cpp")
        prompt_payload = dict(payload)
        prompt_payload["evidence_bundle"] = evidence_bundle.to_prompt_payload()
        raw_model_text = backend.generate(
            LLMRequest(
                role=command,
                prompt=json.dumps(prompt_payload, ensure_ascii=False, sort_keys=True),
                metadata={"worker_command": command},
            )
        )
        # [SECURITY][Risk:High][Scope:pc2_to_pc1_release]
        # The local model can echo prompt fragments or invent PHI-like strings.
        # PC1 only needs a public audit event proving the LLM step ran against
        # released evidence, so the raw model text remains inside PC2.
        llm_step_result = _build_public_llm_step_result(command, raw_model_text, evidence_bundle)
        public_event = {
            "text": llm_step_result["hypothesis"],
            "summary": f"Local LLM completed {command} using released public evidence.",
            "llm_step_result": llm_step_result,
            "raw_model_text_released": False,
            "release_policy": "raw_llm_text_not_released",
        }
        validate_public_payload(public_event)
    except EvidenceError as exc:
        return {"status": "insufficient_evidence", "command": command, "error": exc.code}
    except LLMBackendError as exc:
        return {"status": "waiting_for_llm", "command": command, "error": str(exc)}
    except PublicReleaseError:
        return {"status": "failed", "command": command, "error": "public_payload_rejected"}

    return {
        "status": "ok",
        "command": command,
        "public_output_type": "PublicEventEnvelope",
        "public_event": public_event,
    }


def dispatch_worker_command(
    command: str,
    payload: dict[str, Any],
    *,
    dataset_manifests: dict[str, str | Path] | None = None,
    metrics_files: dict[str, str | Path] | None = None,
    llm_backend: Any | None = None,
) -> tuple[HTTPStatus, dict[str, Any]]:
    dataset_registry = {key: Path(value) for key, value in (dataset_manifests or {}).items()}
    metrics_registry = {key: Path(value) for key, value in (metrics_files or {}).items()}
    try:
        spec = get_command_spec(command)
    except KeyError:
        return HTTPStatus.BAD_REQUEST, {"status": "failed", "error": "unknown_worker_command", "command": command}

    if spec.requires_approval:
        return HTTPStatus.CONFLICT, {"status": "waiting_for_approval", "error": "approval_required", "command": command}

    try:
        if spec.uses_llm:
            return HTTPStatus.OK, _run_llm_command(command, payload, llm_backend=llm_backend)
        return HTTPStatus.OK, _run_data_command(
            command,
            payload,
            dataset_manifests=dataset_registry,
            metrics_files=metrics_registry,
        )
    except WorkerInputError as exc:
        return HTTPStatus.BAD_REQUEST, {"status": "failed", "error": exc.code, "command": command}
    except ReportFinalizerError as exc:
        return HTTPStatus.BAD_REQUEST, {"status": "failed", "error": exc.code, "command": command}
    except PublicReleaseError:
        return HTTPStatus.BAD_REQUEST, {"status": "failed", "error": "public_payload_rejected", "command": command}
    except (KeyError, TypeError, ValueError, OSError):
        # [SECURITY][Risk:High][Scope:worker_response]
        # Do not return exception text here: addon failures can include local
        # paths from PC2. The operator can inspect private PC2 logs separately.
        return HTTPStatus.BAD_REQUEST, {"status": "failed", "error": "command_failed", "command": command}


def make_worker_handler(
    *,
    token: str | None = None,
    allowed_clients: set[str] | None = None,
    dataset_manifests: dict[str, str | Path] | None = None,
    metrics_files: dict[str, str | Path] | None = None,
    public_artifacts: dict[str, str | Path] | None = None,
    llm_backend: Any | None = None,
):
    expected_token = token if token is not None else os.environ.get("PI_AGENT_WORKER_TOKEN")
    client_allowlist = allowed_clients if allowed_clients is not None else parse_allowed_clients(os.environ.get("PI_ALLOWED_CLIENTS"))
    dataset_registry = dataset_manifests if dataset_manifests is not None else {}
    metrics_registry = metrics_files if metrics_files is not None else {}
    public_artifact_registry = {key: Path(value) for key, value in (public_artifacts or {}).items()}
    auth_throttle = AuthThrottle()

    class PIWorkerHandler(BaseHTTPRequestHandler):
        server_version = "PIAgentSecureWorker/0.1"
        # [SECURITY][Risk:Medium][Scope:slowloris]
        # Bound stalled request-read/response-write time. Generous enough for a
        # slow local LLM round trip (CPU time during inference is not socket I/O,
        # so it is not affected) while still capping truly stuck connections.
        timeout = 120

        def log_message(self, fmt: str, *args: Any) -> None:
            return

        def _passes_auth(self, *, path: str) -> bool:
            client_ip = self.client_address[0]
            if not is_client_allowed(client_ip, client_allowlist):
                audit("worker_client_denied", client=client_ip, path=path)
                self._send_json({"error": "client_not_allowed"}, HTTPStatus.FORBIDDEN)
                return False
            if auth_throttle.is_locked(client_ip):
                audit("worker_auth_locked", client=client_ip, path=path)
                self._send_json({"error": "too_many_auth_failures"}, HTTPStatus.TOO_MANY_REQUESTS)
                return False
            if not is_authorized(self.headers, expected_token):
                auth_throttle.register_failure(client_ip)
                audit("worker_auth_denied", client=client_ip, path=path)
                self._send_json({"error": "unauthorized"}, HTTPStatus.UNAUTHORIZED)
                return False
            auth_throttle.register_success(client_ip)
            return True

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            if parsed.path == "/api/health":
                # [SECURITY][Risk:Medium][Scope:worker_fingerprinting]
                # Gate health behind the client IP allowlist (like the other
                # routes) so an arbitrary external host cannot fingerprint the
                # command set, registry sizes, and GPU/LLM status.
                if not is_client_allowed(self.client_address[0], client_allowlist):
                    self._send_json({"error": "client_not_allowed"}, HTTPStatus.FORBIDDEN)
                    return
                specs = list_command_specs()
                self._send_json(
                    {
                        "status": "ok",
                        "worker_version": self.server_version,
                        "auth_required": True,
                        "allowed_clients_configured": bool(client_allowlist),
                        "command_count": len(specs),
                        "commands": [spec.name for spec in specs],
                        "registry": {
                            "dataset_manifest_count": len(dataset_registry),
                            "metrics_file_count": len(metrics_registry),
                            "public_artifact_count": len(public_artifact_registry),
                        },
                        "llm": _public_llm_status(),
                        "gpu": _public_gpu_status(),
                    }
                )
                return

            if parsed.path.startswith("/api/artifacts/"):
                if not self._passes_auth(path="/api/artifacts/"):
                    return
                artifact_id = unquote(parsed.path.removeprefix("/api/artifacts/"))
                status, payload = _load_public_artifact(artifact_id, public_artifact_registry)
                self._send_json(payload, status)
                return

            self._send_json({"error": "not_found"}, HTTPStatus.NOT_FOUND)

        def do_POST(self) -> None:
            parsed = urlparse(self.path)
            if parsed.path != "/api/worker/step":
                self._send_json({"error": "not_found"}, HTTPStatus.NOT_FOUND)
                return
            if not self._passes_auth(path="/api/worker/step"):
                return

            try:
                request = self._read_json_body()
                command = str(request["command"])
                payload = request.get("payload", {})
                if not isinstance(payload, dict):
                    raise ValueError("payload must be object")
            except (KeyError, ValueError, json.JSONDecodeError):
                self._send_json({"status": "failed", "error": "bad_request"}, HTTPStatus.BAD_REQUEST)
                return

            status, response = dispatch_worker_command(
                command,
                payload,
                dataset_manifests=dataset_registry,
                metrics_files=metrics_registry,
                llm_backend=llm_backend,
            )
            audit(
                "worker_dispatch",
                command=command,
                status=str(response.get("status", "")) if isinstance(response, dict) else "",
                http=int(status),
                client=self.client_address[0],
            )
            self._send_json(response, status)

        def _read_json_body(self) -> dict[str, Any]:
            length = validated_content_length(self.headers.get("Content-Length"))
            raw = self.rfile.read(length).decode("utf-8")
            if not raw.strip():
                raise ValueError("empty request body")
            payload = json.loads(raw)
            if not isinstance(payload, dict):
                raise ValueError("request body must be object")
            return payload

        def _send_json(self, payload: dict[str, Any], status: HTTPStatus = HTTPStatus.OK) -> None:
            data = _json_bytes(payload)
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    return PIWorkerHandler


def run_worker_server(
    *,
    host: str,
    port: int,
    token: str,
    allowed_clients: set[str],
    dataset_manifests: dict[str, str | Path] | None = None,
    metrics_files: dict[str, str | Path] | None = None,
    public_artifacts: dict[str, str | Path] | None = None,
    llm_backend: Any | None = None,
) -> None:
    handler = make_worker_handler(
        token=token,
        allowed_clients=allowed_clients,
        dataset_manifests=dataset_manifests,
        metrics_files=metrics_files,
        public_artifacts=public_artifacts,
        llm_backend=llm_backend,
    )
    server = ThreadingHTTPServer((host, port), handler)
    tls_on = maybe_wrap_server_socket(server, "PI_AGENT_WORKER")
    scheme = "https" if tls_on else "http"
    print(f"PI Agent secure worker: {scheme}://{host}:{port}")
    print(f"Allowed clients: {', '.join(sorted(allowed_clients))}")
    print("Press Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping PI Agent secure worker.")
    finally:
        server.server_close()
