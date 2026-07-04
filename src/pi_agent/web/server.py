from __future__ import annotations

import hmac
import json
import os
import re
import ipaddress
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import mimetypes
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

from pi_agent.contracts.cards import validate_public_data_analysis_card_payload, validate_public_report_card_payload
from pi_agent.audit import audit
from pi_agent.tls import maybe_wrap_server_socket
from pi_agent.contracts.events import EVENT_SPECS
from pi_agent.contracts.frontend import frontend_contract
from pi_agent.contracts.release import PublicReleaseError, validate_public_payload
from pi_agent.goals.approval import ProposalApprovalError
from pi_agent.goals.store import GOAL_ID_RE, GoalStore
from pi_agent.resources import web_static_dir
from pi_agent.ratelimit import AuthThrottle
from pi_agent.harness.coscientist import run_coscientist_demo
from pi_agent.harness.trace import read_trace
from pi_agent.remote.client import RemoteWorkerClient, RemoteWorkerError
from pi_agent.worker.commands import get_command_spec, list_command_specs


STATIC_DIR = web_static_dir()
TRACE_ID_RE = re.compile(r"^demo-[0-9a-f]{12}$")
# A blocked-goal reason must be a short snake_case machine code; anything else
# (uppercase/spaces/odd chars) is replaced before it is persisted/emitted.
_SAFE_REASON_RE = re.compile(r"[a-z0-9_]{1,64}")

# Public-event types that carry a single {"reason"} payload — the only shapes a
# goal-block event may use. Worker/transport codes outside this set (e.g.
# worker_unauthorized, client_not_allowed, worker_http_5xx, worker_unsafe_response)
# are mapped to a generic block event so recording never raises an unknown-type
# PublicReleaseError and desyncs the goal.
_BLOCK_EVENT_TYPES = frozenset(
    spec.event_type for spec in EVENT_SPECS if spec.required_payload_keys == ("reason",)
)

# [SECURITY][Risk:Medium][Scope:request_dos]
# Hard ceiling on any request body. The browser-facing PI server only receives
# small JSON (goals, proposals, report-finalize bundles); a much larger body, a
# negative Content-Length, or a non-numeric header is treated as a bad request
# instead of being read into memory or blocking the handler thread.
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


def _is_relative_to(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
    except ValueError:
        return False
    return True


def _public_string(value: str, root: Path, trace_id: str) -> str:
    run_dir = root / trace_id
    run_dir_text = str(run_dir)
    root_text = str(root)
    if value.startswith(run_dir_text):
        return f"{trace_id}/{Path(value).name}"
    if root_text in value:
        return value.replace(root_text, "[LOCAL_OUTPUT_ROOT]")
    return value


def _public_payload(value: Any, root: Path, trace_id: str) -> Any:
    if isinstance(value, str):
        return _public_string(value, root, trace_id)
    if isinstance(value, list):
        return [_public_payload(item, root, trace_id) for item in value]
    if isinstance(value, dict):
        return {key: _public_payload(item, root, trace_id) for key, item in value.items()}
    return value


def _public_events(events: list[dict[str, Any]], root: Path, trace_id: str) -> list[dict[str, Any]]:
    return [_public_payload(event, root, trace_id) for event in events]


def _collect_public_cards(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    cards_by_id: dict[str, dict[str, Any]] = {}
    for event in events:
        payload = event.get("public_payload", {})
        if not isinstance(payload, dict):
            continue
        public_card = payload.get("public_card")
        if isinstance(public_card, dict):
            # [AUDIT][Risk:Major][Scope:report_provenance]
            # Reused public card IDs represent reruns of the same analysis
            # surface. The final report should summarize the latest released
            # aggregate card, not mix stale and current versions.
            card_id = str(public_card.get("card_id", "")).strip()
            if card_id:
                card_with_source = dict(public_card)
                card_with_source["source_event_id"] = str(event.get("event_id", ""))
                cards_by_id[card_id] = card_with_source
    return list(cards_by_id.values())


def _compat_api_enabled() -> bool:
    return os.environ.get("PI_AGENT_ENABLE_COMPAT_API") == "1"


def _worker_endpoint_kind(worker_url: str) -> str:
    """Classify worker connectivity without exposing the configured URL."""

    clean = worker_url.strip()
    if not clean:
        return "not_configured"
    parsed = urlparse(clean)
    host = parsed.hostname or ""
    if not host:
        return "invalid"
    if host == "localhost":
        return "loopback"
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return "hostname"
    if address.is_loopback:
        return "loopback"
    if address.version == 4 and address in ipaddress.ip_network("100.64.0.0/10"):
        return "private_overlay_ipv4"
    if address.is_private:
        return "private_ipv4" if address.version == 4 else "private_ipv6"
    if address.is_global:
        return "public_ip"
    return "non_global_ip"


def _is_loopback_bind_host(host: str) -> bool:
    clean = host.strip().lower()
    if clean == "localhost":
        return True
    if clean in {"", "0.0.0.0", "::"}:
        return False
    try:
        return ipaddress.ip_address(clean).is_loopback
    except ValueError:
        return False


def validate_web_bind_security(host: str) -> None:
    """Reject accidental open Web UI binds without an API token."""

    if _is_loopback_bind_host(host):
        return
    if os.environ.get("PI_AGENT_WEB_TOKEN", "").strip():
        return
    # [SECURITY][Risk:High][Scope:pc1_web_api]
    # Goal creation, proposal approval, and worker execution are protected by
    # PI_AGENT_WEB_TOKEN only when that env var is set. A non-loopback bind
    # without the token would expose the operator API to any reachable host.
    raise ValueError("web_token_required_for_non_loopback_bind")


def _runtime_health() -> dict[str, Any]:
    worker_url = os.environ.get("PI_WORKER_URL", "").strip()
    worker_token = os.environ.get("PI_AGENT_WORKER_TOKEN", "").strip()
    worker_url_configured = bool(worker_url)
    worker_auth_configured = bool(worker_token)
    worker_configured = worker_url_configured and worker_auth_configured
    return {
        "worker_configured": worker_configured,
        "worker_url_configured": worker_url_configured,
        "worker_auth_configured": worker_auth_configured,
        "worker_endpoint_kind": _worker_endpoint_kind(worker_url),
        "run_mode": "remote_worker" if worker_configured else "local_api_only",
    }


def _public_worker_check_payload(status: str, *, worker_health: dict[str, Any] | None = None, error: str = "") -> dict[str, Any]:
    runtime = _runtime_health()
    worker_health = worker_health or {}
    registry = worker_health.get("registry") if isinstance(worker_health.get("registry"), dict) else {}
    llm = worker_health.get("llm") if isinstance(worker_health.get("llm"), dict) else {}
    gpu = worker_health.get("gpu") if isinstance(worker_health.get("gpu"), dict) else {}
    commands = worker_health.get("commands", [])
    safe_commands = [str(command) for command in commands] if isinstance(commands, list) else []
    expected_commands = [spec.name for spec in list_command_specs()]
    safe_command_set = set(safe_commands)
    expected_command_set = set(expected_commands)
    missing_commands = [command for command in expected_commands if command not in safe_command_set] if worker_health else []
    extra_commands = [command for command in safe_commands if command not in expected_command_set] if worker_health else []
    registry_status = "unknown"
    if worker_health:
        registry_status = "compatible" if not missing_commands else "mismatch"
    return {
        "status": status,
        "error": error,
        "worker": {
            "reachable": status == "ok",
            "endpoint_kind": runtime["worker_endpoint_kind"],
            "auth_configured": runtime["worker_auth_configured"],
            "health_status": str(worker_health.get("status", "")) if worker_health else "",
            "worker_version": str(worker_health.get("worker_version", "")) if worker_health else "",
            "allowed_clients_configured": bool(worker_health.get("allowed_clients_configured", False)) if worker_health else False,
            "command_count": int(worker_health.get("command_count", len(safe_commands))) if worker_health else 0,
            "commands": safe_commands,
            # [QA][Compatibility]
            # The PC1 UI drives a fixed guided flow. If PC2 is running an older
            # worker registry, surface the exact public command mismatch here
            # instead of letting the operator discover it halfway through a run.
            "expected_command_count": len(expected_commands),
            "registry_status": registry_status,
            "missing_commands": missing_commands,
            "extra_commands": extra_commands,
            "registry": {
                "dataset_manifest_count": int(registry.get("dataset_manifest_count", 0)),
                "metrics_file_count": int(registry.get("metrics_file_count", 0)),
                "public_artifact_count": int(registry.get("public_artifact_count", 0)),
            },
            "llm": {
                "backend": str(llm.get("backend", "llama_cpp")),
                "status": str(llm.get("status", "unknown")),
                "base_url_kind": str(llm.get("base_url_kind", "unknown")),
                "model_configured": bool(llm.get("model_configured", False)),
            },
            "gpu": {
                "status": str(gpu.get("status", "unknown")),
                "summary": str(gpu.get("summary", "")),
            },
        },
    }


def _collect_public_report_events(events: list[dict[str, Any]], cards: list[dict[str, Any]]) -> list[dict[str, Any]]:
    current_card_source_event_ids = {
        str(card.get("source_event_id", ""))
        for card in cards
        if str(card.get("source_event_id", ""))
    }
    needs_review_preflight_event_ids = {
        str(card.get("source_event_id", ""))
        for card in cards
        if card.get("status") == "needs_review"
        and card.get("analysis_type") == "dataset_preflight"
        and str(card.get("source_event_id", ""))
    }
    report_events: list[dict[str, Any]] = []
    for event in events:
        event_type = str(event.get("event_type", ""))
        if event_type not in {"llm_public_event", "data_preflight_review_acknowledged"}:
            continue
        payload = event.get("public_payload", {})
        if not isinstance(payload, dict):
            continue
        if event_type == "llm_public_event":
            if not isinstance(payload.get("public_event"), dict):
                continue
            if not _llm_event_matches_current_evidence(payload, current_card_source_event_ids):
                continue
        if event_type == "data_preflight_review_acknowledged":
            preflight_event_id = str(payload.get("preflight_event_id", ""))
            # [AUDIT][Risk:Major][Scope:report_provenance]
            # Keep final reports tied to current evidence. If a card was
            # superseded by a later run with the same card_id, its old review
            # acknowledgement must not be sent to PC2 as part of the final
            # report input.
            if preflight_event_id not in needs_review_preflight_event_ids:
                continue
        report_events.append(
            {
                "event_id": str(event.get("event_id", "")),
                "event_type": event_type,
                "public_payload": payload,
            }
        )
    return report_events


def _llm_event_matches_current_evidence(payload: dict[str, Any], current_card_source_event_ids: set[str]) -> bool:
    evidence_refs = payload.get("evidence_refs")
    if evidence_refs is None:
        return True
    if not isinstance(evidence_refs, list):
        return False
    for raw_ref in evidence_refs:
        if not isinstance(raw_ref, dict):
            return False
        if str(raw_ref.get("type", "")) != "DataAnalysisCard":
            continue
        source_event_id = str(raw_ref.get("source_event_id", ""))
        # [AUDIT][Risk:Major][Scope:report_provenance]
        # A report can include LLM narrative only while its recorded analysis
        # evidence revision is still part of the latest public card set. Card
        # IDs are reusable across reruns; event IDs are the immutable revision.
        if not source_event_id or source_event_id not in current_card_source_event_ids:
            return False
    return True


def _proposal_evidence_refs(command_args: dict[str, Any]) -> list[dict[str, Any]]:
    evidence_bundle = command_args.get("evidence_bundle")
    if not isinstance(evidence_bundle, dict):
        return []
    raw_refs = evidence_bundle.get("refs", [])
    if not isinstance(raw_refs, list):
        return []
    refs: list[dict[str, Any]] = []
    for raw_ref in raw_refs:
        if not isinstance(raw_ref, dict):
            continue
        ref = {
            "id": str(raw_ref.get("id", "")),
            "type": str(raw_ref.get("type", "")),
            "summary": str(raw_ref.get("summary", "")),
        }
        source_event_id = str(raw_ref.get("source_event_id", "")).strip()
        if source_event_id:
            ref["source_event_id"] = source_event_id
        refs.append(ref)
    return refs


def _report_evidence_not_ready(cards: list[dict[str, Any]], report_events: list[dict[str, Any]]) -> bool:
    acknowledged_preflight_event_ids = {
        str(event.get("public_payload", {}).get("preflight_event_id", ""))
        for event in report_events
        if event.get("event_type") == "data_preflight_review_acknowledged"
        and isinstance(event.get("public_payload", {}), dict)
        and event.get("public_payload", {}).get("preflight_status") == "needs_review"
    }
    for card in cards:
        # [AUDIT][Risk:Major][Scope:goal_completion_gate]
        # PC1 is the orchestrator and must not rely only on the PC2 finalizer
        # to decide whether a goal can close. Public-safe cards with
        # `needs_review` require a matching human acknowledgement event;
        # `blocked` or `failed` evidence remains non-terminal.
        card_status = str(card.get("status", ""))
        if card_status == "ok":
            continue
        if (
            card_status == "needs_review"
            and card.get("analysis_type") == "dataset_preflight"
            and str(card.get("source_event_id", "")) in acknowledged_preflight_event_ids
        ):
            continue
        return True
    return False


def _report_scope_mismatch(cards: list[dict[str, Any]]) -> bool:
    # [AUDIT][Risk:Major][Scope:report_provenance]
    # PC1 owns orchestration, so it must reject mixed dataset/run scopes before
    # sending final-report input to PC2. PC2 repeats the same guard, but this
    # gate prevents a remote worker call from seeing an invalid evidence bundle.
    scopes = {
        str(card.get("analysis_scope", "")).strip()
        for card in cards
        if str(card.get("analysis_scope", "")).strip()
    }
    return len(scopes) > 1


def _report_sources_match_input_cards(report: Any, cards: list[dict[str, Any]]) -> bool:
    if not isinstance(report, dict):
        return False
    raw_source_ids = report.get("source_card_ids")
    if not isinstance(raw_source_ids, list):
        return False
    source_ids = [str(source_id).strip() for source_id in raw_source_ids]
    if any(not source_id for source_id in source_ids):
        return False
    input_card_ids = [str(card.get("card_id", "")).strip() for card in cards]
    if any(not card_id for card_id in input_card_ids):
        return False
    # [AUDIT][Risk:High][Scope:report_provenance]
    # A remote worker can return a structurally valid PublicReportCard that
    # cites an unreleased or stale card. PC1 must bind terminal reports to the
    # exact public evidence bundle it sent for finalization.
    input_card_id_set = set(input_card_ids)
    if set(source_ids) != input_card_id_set or len(source_ids) != len(set(source_ids)):
        return False

    # [AUDIT][Risk:High][Scope:report_provenance]
    # Top-level source_card_ids are not enough: report sections/charts can carry
    # their own card references. Any nested data-card reference must still point
    # to the current public cards PC1 sent to PC2. LLM/public-event sections may
    # omit card_id and remain valid.
    if not _nested_report_card_refs_match(report.get("sections", []), input_card_id_set):
        return False
    if not _nested_report_card_refs_match(report.get("charts", []), input_card_id_set):
        return False

    return True


def _nested_report_card_refs_match(items: Any, input_card_ids: set[str]) -> bool:
    if not isinstance(items, list):
        return True
    for item in items:
        if not isinstance(item, dict):
            continue
        for key in ("card_id", "source_card_id"):
            card_id = str(item.get(key, "")).strip()
            if card_id and card_id not in input_card_ids:
                return False
    return True


def _matches_worker_public_output_contract(worker_result: dict[str, Any], expected_output_type: str) -> bool:
    if not _worker_public_outputs_are_release_safe(worker_result):
        return False

    status = str(worker_result.get("status", ""))
    if status in {"failed", "waiting_for_llm", "insufficient_evidence"}:
        return True

    public_output_type = str(worker_result.get("public_output_type", ""))
    if public_output_type != expected_output_type:
        return False
    if expected_output_type == "DataAnalysisCard":
        public_card = worker_result.get("public_card")
        if not isinstance(public_card, dict) or not public_card:
            return False
        try:
            validate_public_data_analysis_card_payload(public_card)
        except PublicReleaseError:
            return False
        return True
    if expected_output_type == "PublicEventEnvelope":
        public_event = worker_result.get("public_event")
        return isinstance(public_event, dict) and bool(public_event)
    if expected_output_type == "PublicReportCard":
        public_report = worker_result.get("public_report")
        return isinstance(public_report, dict) and bool(public_report)
    return False


def _worker_public_outputs_are_release_safe(worker_result: dict[str, Any]) -> bool:
    try:
        public_card = worker_result.get("public_card")
        if public_card not in (None, {}):
            if not isinstance(public_card, dict):
                return False
            validate_public_payload(public_card)
            validate_public_data_analysis_card_payload(public_card)

        public_report = worker_result.get("public_report")
        if public_report not in (None, {}):
            if not isinstance(public_report, dict):
                return False
            validate_public_report_card_payload(public_report)

        public_event = worker_result.get("public_event")
        if public_event not in (None, {}):
            if not isinstance(public_event, dict):
                return False
            validate_public_payload(public_event)
    except PublicReleaseError:
        return False
    return True


WORKER_RESULT_PUBLIC_FIELDS = (
    "status",
    "command",
    "public_output_type",
    "public_card",
    "public_event",
    "public_report",
)


def _public_worker_result_view(worker_result: dict[str, Any]) -> dict[str, Any]:
    # [SECURITY][Risk:High][Scope:pc2_to_pc1_egress]
    # Forward only the known public-contract fields to the browser. The remote
    # client already release-validates the whole response, but rebuilding the
    # view from an allowlist means PC1 never echoes unexpected worker keys even
    # if the contract grows or a field slips past a future validator change.
    return {key: worker_result[key] for key in WORKER_RESULT_PUBLIC_FIELDS if key in worker_result}


def make_handler(output_root: str | Path):
    root = Path(output_root).resolve()
    goal_store = GoalStore(root / "goals")
    auth_throttle = AuthThrottle()

    class CoScientistHandler(BaseHTTPRequestHandler):
        server_version = "PICoScientist/0.1"
        # [SECURITY][Risk:Medium][Scope:slowloris]
        # Bound how long a single client connection may stall during request
        # read or response write so a slow/partial sender cannot pin a handler
        # thread indefinitely.
        timeout = 60

        def log_message(self, fmt: str, *args: Any) -> None:
            return

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            if parsed.path == "/":
                self._send_file(STATIC_DIR / "index.html", "text/html; charset=utf-8")
                return
            if parsed.path.startswith("/static/"):
                self._send_static_asset(parsed.path)
                return
            if parsed.path == "/api/health":
                self._send_json(
                    {
                        "status": "ok",
                        "auth_required": bool(os.environ.get("PI_AGENT_WEB_TOKEN")),
                        "compat_api_enabled": _compat_api_enabled(),
                        **_runtime_health(),
                    }
                )
                return
            if parsed.path == "/api/worker/check":
                self._handle_worker_check()
                return
            if parsed.path == "/api/frontend-contract":
                self._send_json(frontend_contract())
                return
            if parsed.path == "/api/goals":
                if not self._is_authorized():
                    self._send_json({"error": "unauthorized"}, HTTPStatus.UNAUTHORIZED)
                    return
                try:
                    limit = int(parse_qs(parsed.query).get("limit", ["20"])[0])
                    goals = goal_store.list_goals(limit=limit)
                except (ValueError, TypeError):
                    self._send_json({"error": "bad_request"}, HTTPStatus.BAD_REQUEST)
                    return
                self._send_json({"goals": goals})
                return
            if parsed.path.startswith("/api/goals/") and parsed.path.endswith("/events"):
                if not self._is_authorized():
                    self._send_json({"error": "unauthorized"}, HTTPStatus.UNAUTHORIZED)
                    return
                goal_id = self._goal_id_from_path(parsed.path, suffix="/events")
                if goal_id is None:
                    self._send_json({"error": "invalid_goal_id"}, HTTPStatus.BAD_REQUEST)
                    return
                try:
                    cursor = int(parse_qs(parsed.query).get("cursor", ["0"])[0])
                    events = goal_store.read_events(goal_id, cursor=cursor)
                    goal = goal_store.load_goal(goal_id)
                except (ValueError, TypeError):
                    self._send_json({"error": "invalid_goal_id"}, HTTPStatus.BAD_REQUEST)
                    return
                self._send_json({"goal_id": goal_id, "goal": goal.to_public_dict(), "events": events})
                return
            if parsed.path.startswith("/api/trace/"):
                if not _compat_api_enabled():
                    self._send_json({"error": "not_found"}, HTTPStatus.NOT_FOUND)
                    return
                trace_id = unquote(parsed.path.removeprefix("/api/trace/"))
                trace_path = self._resolve_trace_path(trace_id)
                if trace_path is None:
                    self._send_json({"error": "bad_trace_id", "trace_id": trace_id}, HTTPStatus.BAD_REQUEST)
                    return
                if not self._is_authorized():
                    self._send_json({"error": "unauthorized"}, HTTPStatus.UNAUTHORIZED)
                    return
                if not trace_path.exists():
                    self._send_json({"error": "trace_not_found", "trace_id": trace_id}, HTTPStatus.NOT_FOUND)
                    return
                self._send_json({"trace_id": trace_id, "events": _public_events(read_trace(trace_path), root, trace_id)})
                return
            self._send_json({"error": "not_found"}, HTTPStatus.NOT_FOUND)

        def _handle_worker_check(self) -> None:
            if not self._is_authorized():
                self._send_json({"error": "unauthorized"}, HTTPStatus.UNAUTHORIZED)
                return
            worker_url = os.environ.get("PI_WORKER_URL", "").strip()
            worker_token = os.environ.get("PI_AGENT_WORKER_TOKEN", "").strip()
            if not worker_url or not worker_token:
                self._send_json(_public_worker_check_payload("not_configured"))
                return
            try:
                worker = RemoteWorkerClient(worker_url, token=worker_token)
                worker_health = worker.health()
            except RemoteWorkerError as exc:
                self._send_json(_public_worker_check_payload(exc.code, error=exc.code))
                return
            except ValueError:
                self._send_json(_public_worker_check_payload("worker_config_invalid", error="worker_config_invalid"))
                return
            self._send_json(_public_worker_check_payload("ok", worker_health=worker_health))

        def do_POST(self) -> None:
            parsed = urlparse(self.path)
            if parsed.path == "/api/goals":
                self._handle_create_goal()
                return
            if parsed.path.startswith("/api/goals/") and parsed.path.endswith("/messages"):
                self._handle_goal_message(parsed.path)
                return
            if parsed.path.startswith("/api/goals/") and parsed.path.endswith("/approve-proposal"):
                self._handle_approve_proposal(parsed.path)
                return
            if parsed.path.startswith("/api/goals/") and parsed.path.endswith("/run-approved-step"):
                self._handle_run_approved_step(parsed.path)
                return
            if parsed.path.startswith("/api/goals/") and parsed.path.endswith("/finalize-report"):
                self._handle_finalize_report(parsed.path)
                return
            if parsed.path.startswith("/api/goals/") and parsed.path.endswith("/acknowledge-data-review"):
                self._handle_acknowledge_data_review(parsed.path)
                return
            if parsed.path.startswith("/api/goals/") and parsed.path.endswith("/resume"):
                self._handle_resume_goal(parsed.path)
                return
            if parsed.path != "/api/run":
                self._send_json({"error": "not_found"}, HTTPStatus.NOT_FOUND)
                return
            if not _compat_api_enabled():
                self._send_json({"error": "not_found"}, HTTPStatus.NOT_FOUND)
                return
            if not self._is_authorized():
                self._send_json({"error": "unauthorized"}, HTTPStatus.UNAUTHORIZED)
                return

            try:
                payload = self._read_json_body()
                case = str(payload.get("case", "safe_demo"))
                backend = str(payload.get("backend", "llama_cpp"))
                if case not in {"safe_demo", "phi_leak"}:
                    raise ValueError(f"invalid case: {case}")
                if backend != "llama_cpp":
                    raise ValueError(f"invalid backend: {backend}")
            except (ValueError, json.JSONDecodeError) as exc:
                self._send_json({"error": "bad_request", "detail": str(exc)}, HTTPStatus.BAD_REQUEST)
                return

            result = run_coscientist_demo(case=case, output_root=root, backend_name=backend)
            events = _public_events(result.events or read_trace(result.trace_path), root, result.trace_id)
            self._send_json(
                {
                    "status": result.status,
                    "trace_id": result.trace_id,
                    "events": events,
                    "report": _public_string(result.report, root, result.trace_id),
                    "artifact_paths_public": result.artifact_paths_public,
                    "backend": result.backend,
                    "blocked_terms": result.blocked_terms,
                    "capabilities": result.capabilities,
                },
                HTTPStatus.OK,
            )

        def _handle_create_goal(self) -> None:
            if not self._is_authorized():
                self._send_json({"error": "unauthorized"}, HTTPStatus.UNAUTHORIZED)
                return
            try:
                payload = self._read_json_body()
                title = str(payload.get("title", "")).strip()
                objective = str(payload.get("objective", "")).strip()
                if not title or not objective:
                    raise ValueError("title and objective are required")
                goal = goal_store.create_goal(title=title, objective=objective)
                goal_store.append_public_event(goal.goal_id, "goal_created", {"title": title, "objective": objective})
            except (ValueError, json.JSONDecodeError):
                self._send_json({"error": "bad_request"}, HTTPStatus.BAD_REQUEST)
                return
            audit("goal_created", goal_id=goal.goal_id, client=self.client_address[0])
            self._send_json({"goal": goal.to_public_dict()}, HTTPStatus.CREATED)

        def _handle_goal_message(self, path: str) -> None:
            if not self._is_authorized():
                self._send_json({"error": "unauthorized"}, HTTPStatus.UNAUTHORIZED)
                return
            goal_id = self._goal_id_from_path(path, suffix="/messages")
            if goal_id is None:
                self._send_json({"error": "invalid_goal_id"}, HTTPStatus.BAD_REQUEST)
                return
            try:
                payload = self._read_json_body()
                message = str(payload.get("message", "")).strip()
                command = str(payload.get("command", "analyze_data")).strip() or "analyze_data"
                command_args = payload.get("command_args")
                evidence_refs = payload.get("evidence_refs")
                if command_args is None and command == "analyze_data":
                    command_args = {"manifest_id": "synthetic-demo"}
                if evidence_refs is None and command == "analyze_data":
                    evidence_refs = ["operator-question"]
                if command_args is None:
                    command_args = {}
                if evidence_refs is None:
                    evidence_refs = []
                if not message or not isinstance(command_args, dict) or not isinstance(evidence_refs, list):
                    raise ValueError("invalid message payload")
                proposal = goal_store.propose_step(
                    goal_id,
                    command=command,
                    command_args=command_args,
                    evidence_refs=[str(item) for item in evidence_refs],
                    summary=message,
                )
                goal = goal_store.load_goal(goal_id)
            except ValueError as exc:
                code = str(exc)
                if code in {"data_preflight_required", "data_preflight_review_required", "goal_blocked", "goal_completed"}:
                    self._send_json({"error": code}, HTTPStatus.CONFLICT)
                    return
                if code in {"unknown_worker_command", "command_not_proposable"}:
                    self._send_json({"error": code}, HTTPStatus.BAD_REQUEST)
                    return
                self._send_json({"error": "bad_request"}, HTTPStatus.BAD_REQUEST)
                return
            except json.JSONDecodeError:
                self._send_json({"error": "bad_request"}, HTTPStatus.BAD_REQUEST)
                return
            self._send_json({"goal": goal.to_public_dict(), "proposal": proposal.to_public_dict()})

        def _handle_approve_proposal(self, path: str) -> None:
            if not self._is_authorized():
                self._send_json({"error": "unauthorized"}, HTTPStatus.UNAUTHORIZED)
                return
            goal_id = self._goal_id_from_path(path, suffix="/approve-proposal")
            if goal_id is None:
                self._send_json({"error": "invalid_goal_id"}, HTTPStatus.BAD_REQUEST)
                return
            try:
                payload = self._read_json_body()
                step_id = str(payload["step_id"])
                proposal_hash = str(payload["proposal_hash"])
                goal = goal_store.approve_proposal(goal_id, step_id, proposal_hash)
            except ProposalApprovalError as exc:
                self._send_json({"error": exc.code}, HTTPStatus.CONFLICT)
                return
            except ValueError as exc:
                code = str(exc)
                if code in {"goal_blocked", "goal_completed"}:
                    self._send_json({"error": code}, HTTPStatus.CONFLICT)
                    return
                self._send_json({"error": "bad_request"}, HTTPStatus.BAD_REQUEST)
                return
            except (KeyError, ValueError, json.JSONDecodeError):
                self._send_json({"error": "bad_request"}, HTTPStatus.BAD_REQUEST)
                return
            audit("proposal_approved", goal_id=goal_id, step_id=step_id, client=self.client_address[0])
            self._send_json({"goal": goal.to_public_dict()})

        def _handle_run_approved_step(self, path: str) -> None:
            if not self._is_authorized():
                self._send_json({"error": "unauthorized"}, HTTPStatus.UNAUTHORIZED)
                return
            goal_id = self._goal_id_from_path(path, suffix="/run-approved-step")
            if goal_id is None:
                self._send_json({"error": "invalid_goal_id"}, HTTPStatus.BAD_REQUEST)
                return
            try:
                payload = self._read_json_body()
                step_id = str(payload["step_id"])
                proposal_hash = str(payload["proposal_hash"])
                proposal = goal_store.get_approved_step(goal_id, step_id, proposal_hash)
            except ProposalApprovalError as exc:
                self._send_json({"error": exc.code}, HTTPStatus.CONFLICT)
                return
            except ValueError as exc:
                code = str(exc)
                if code in {"goal_blocked", "goal_completed"}:
                    self._send_json({"error": code}, HTTPStatus.CONFLICT)
                    return
                self._send_json({"error": "bad_request"}, HTTPStatus.BAD_REQUEST)
                return
            except (KeyError, ValueError, json.JSONDecodeError):
                self._send_json({"error": "bad_request"}, HTTPStatus.BAD_REQUEST)
                return

            worker_url = os.environ.get("PI_WORKER_URL", "").strip()
            worker_token = os.environ.get("PI_AGENT_WORKER_TOKEN", "").strip()
            if not worker_url or not worker_token:
                goal = self._mark_goal_blocked(goal_id, "worker_unavailable")
                self._send_json({"error": "worker_unavailable", "goal": goal.to_public_dict()}, HTTPStatus.SERVICE_UNAVAILABLE)
                return

            try:
                worker = RemoteWorkerClient(worker_url, token=worker_token)
                worker_result = worker.run_step(proposal.command, proposal.command_args)
                worker_status = str(worker_result.get("status", ""))
                worker_command = str(worker_result.get("command", proposal.command))
                public_card = worker_result.get("public_card", {})
                card_status = public_card.get("status", "") if isinstance(public_card, dict) else ""
                public_event = worker_result.get("public_event", {})
                # [AUDIT][Risk:High][Scope:approval_integrity]
                # PC1 approved exactly one command. A PC2 response for any other
                # command is a protocol violation and must not be recorded as the
                # approved step result.
                if worker_command != proposal.command:
                    goal = self._mark_goal_blocked(goal_id, "worker_protocol_error")
                    self._send_json(
                        {
                            "error": "worker_protocol_error",
                            "goal": goal.to_public_dict(),
                            "worker_result": {
                                "status": "failed",
                                "command": proposal.command,
                                "error": "worker_protocol_error",
                            },
                        },
                        HTTPStatus.BAD_GATEWAY,
                    )
                    return
                command_spec = get_command_spec(proposal.command)
                if worker_status == "failed":
                    goal = self._mark_goal_blocked(goal_id, "worker_step_failed")
                    self._send_json(
                        {
                            "goal": goal.to_public_dict(),
                            "worker_result": {
                                "status": "failed",
                                "command": worker_command,
                                "error": "worker_step_failed",
                            },
                        }
                    )
                    return
                # [AUDIT][Risk:Major][Scope:goal_recovery]
                # Local LLM unavailability is a readiness pause, not a completed
                # step attempt. Keep the approval retryable and avoid writing
                # `step_started` until PC2 can actually run the approved LLM step.
                if worker_status == "waiting_for_llm":
                    if not command_spec.uses_llm:
                        goal = self._mark_goal_blocked(goal_id, "worker_protocol_error")
                        self._send_json(
                            {
                                "error": "worker_protocol_error",
                                "goal": goal.to_public_dict(),
                                "worker_result": {
                                    "status": "failed",
                                    "command": proposal.command,
                                    "error": "worker_protocol_error",
                                },
                            },
                            HTTPStatus.BAD_GATEWAY,
                        )
                        return
                    goal_store.append_public_event(
                        goal_id,
                        "llm_unavailable",
                        {
                            "step_id": proposal.step_id,
                            "command": worker_command,
                            "worker_status": "waiting_for_llm",
                        },
                    )
                    goal = goal_store.update_goal(goal_id, phase="waiting_for_llm", llm_status="unavailable")
                    self._send_json(
                        {
                            "goal": goal.to_public_dict(),
                            "worker_result": {
                                "status": "waiting_for_llm",
                                "command": worker_command,
                                "error": "llm_unavailable",
                            },
                        }
                    )
                    return
                # [AUDIT][Risk:High][Scope:public_release_contract]
                # PC1 can only advance the goal when PC2 returns the public
                # schema declared by the approved command. Otherwise a malformed
                # or mismatched worker response could be recorded as evidence for
                # the wrong co-scientist stage.
                if not _matches_worker_public_output_contract(worker_result, command_spec.public_output_type):
                    goal = self._mark_goal_blocked(goal_id, "worker_protocol_error")
                    self._send_json(
                        {
                            "error": "worker_protocol_error",
                            "goal": goal.to_public_dict(),
                            "worker_result": {
                                "status": "failed",
                                "command": proposal.command,
                                "error": "worker_protocol_error",
                            },
                        },
                        HTTPStatus.BAD_GATEWAY,
                    )
                    return
                # [AUDIT][Risk:Major][Scope:goal_recovery]
                # Consume the approval only after PC2 responds. A network failure
                # before any worker response must leave the approved step retryable
                # after an explicit operator resume.
                consumed = goal_store.consume_approved_step(goal_id, proposal.step_id)
                audit(
                    "step_run",
                    goal_id=goal_id,
                    step_id=consumed.step_id,
                    command=worker_command,
                    status=worker_status,
                    client=self.client_address[0],
                )
                goal_store.append_public_event(
                    goal_id,
                    "step_result_card",
                    {
                        "step_id": consumed.step_id,
                        "worker_status": str(worker_result.get("status", "unknown")),
                        "command": str(worker_result.get("command", consumed.command)),
                        "public_output_type": str(worker_result.get("public_output_type", "")),
                        "public_card": worker_result.get("public_card", {}),
                    },
                )
                if worker_status == "ok" and isinstance(public_event, dict) and public_event:
                    evidence_refs = _proposal_evidence_refs(consumed.command_args)
                    goal_store.append_public_event(
                        goal_id,
                        "llm_public_event",
                        {
                            "step_id": consumed.step_id,
                            "command": str(worker_result.get("command", consumed.command)),
                            "public_event": public_event,
                            "evidence_refs": evidence_refs,
                        },
                    )
                if worker_status == "insufficient_evidence":
                    goal = self._mark_goal_blocked(goal_id, "insufficient_evidence")
                elif worker_status == "failed" or str(card_status) == "failed":
                    goal = self._mark_goal_blocked(goal_id, "worker_step_failed")
                elif worker_status == "blocked" or str(card_status) == "blocked":
                    goal = self._mark_goal_blocked(goal_id, "worker_step_blocked")
                else:
                    goal = goal_store.update_goal(goal_id, phase="reviewing")
            except ProposalApprovalError as exc:
                self._send_json({"error": exc.code}, HTTPStatus.CONFLICT)
                return
            except RemoteWorkerError as exc:
                goal = self._mark_goal_blocked(goal_id, exc.code)
                status = HTTPStatus.SERVICE_UNAVAILABLE if exc.code == "worker_unavailable" else HTTPStatus.BAD_GATEWAY
                self._send_json({"error": exc.code, "goal": goal.to_public_dict()}, status)
                return
            except ValueError:
                goal = self._mark_goal_blocked(goal_id, "release_validation_failed")
                self._send_json({"error": "release_validation_failed", "goal": goal.to_public_dict()}, HTTPStatus.BAD_GATEWAY)
                return

            # Defense-in-depth: validate the ENTIRE worker_result envelope (not
            # just its known public_* sub-objects), then forward only the
            # allowlisted public-contract fields to the browser, so no unexpected
            # extra key can smuggle private data even if validation has a gap.
            try:
                validate_public_payload(worker_result)
            except PublicReleaseError:
                goal = self._mark_goal_blocked(goal_id, "release_validation_failed")
                self._send_json({"error": "release_validation_failed", "goal": goal.to_public_dict()}, HTTPStatus.BAD_GATEWAY)
                return
            self._send_json({"goal": goal.to_public_dict(), "worker_result": _public_worker_result_view(worker_result)})

        def _handle_finalize_report(self, path: str) -> None:
            if not self._is_authorized():
                self._send_json({"error": "unauthorized"}, HTTPStatus.UNAUTHORIZED)
                return
            goal_id = self._goal_id_from_path(path, suffix="/finalize-report")
            if goal_id is None:
                self._send_json({"error": "invalid_goal_id"}, HTTPStatus.BAD_REQUEST)
                return
            try:
                payload = self._read_json_body()
                title = str(payload.get("title") or "PI Agent final report").strip()
                if not title:
                    raise ValueError("title is required")
                events = goal_store.read_events(goal_id, cursor=0)
                cards = _collect_public_cards(events)
                report_events = _collect_public_report_events(events, cards)
            except (ValueError, json.JSONDecodeError):
                self._send_json({"error": "bad_request"}, HTTPStatus.BAD_REQUEST)
                return
            goal = goal_store.load_goal(goal_id)
            if goal.status == "blocked" or goal.phase == "blocked":
                self._send_json({"error": "goal_blocked", "goal": goal.to_public_dict()}, HTTPStatus.CONFLICT)
                return
            if not cards:
                self._send_json({"error": "no_public_cards"}, HTTPStatus.CONFLICT)
                return
            if _report_evidence_not_ready(cards, report_events):
                self._send_json({"error": "report_evidence_not_ready", "goal": goal.to_public_dict()}, HTTPStatus.CONFLICT)
                return
            if _report_scope_mismatch(cards):
                self._send_json({"error": "report_scope_mismatch", "goal": goal.to_public_dict()}, HTTPStatus.CONFLICT)
                return
            if goal.status == "completed" or goal.phase == "completed":
                self._send_json({"error": "goal_completed", "goal": goal.to_public_dict()}, HTTPStatus.CONFLICT)
                return
            if goal.phase != "reviewing":
                self._send_json({"error": "goal_not_ready_for_report", "goal": goal.to_public_dict()}, HTTPStatus.CONFLICT)
                return

            worker_url = os.environ.get("PI_WORKER_URL", "").strip()
            worker_token = os.environ.get("PI_AGENT_WORKER_TOKEN", "").strip()
            if not worker_url or not worker_token:
                goal = self._mark_goal_blocked(goal_id, "worker_unavailable")
                self._send_json({"error": "worker_unavailable", "goal": goal.to_public_dict()}, HTTPStatus.SERVICE_UNAVAILABLE)
                return

            try:
                worker = RemoteWorkerClient(worker_url, token=worker_token)
                worker_result = worker.run_step("finalize_report", {"title": title, "cards": cards, "events": report_events})
                worker_status = str(worker_result.get("status", ""))
                worker_command = str(worker_result.get("command", ""))
                report_spec = get_command_spec("finalize_report")
                # [AUDIT][Risk:High][Scope:report_provenance]
                # A final report closes the public goal. Only a worker response
                # for the exact `finalize_report` command and declared
                # `PublicReportCard` schema can complete the session.
                if worker_status == "ok" and (
                    worker_command != "finalize_report"
                    or not _matches_worker_public_output_contract(worker_result, report_spec.public_output_type)
                    or not _report_sources_match_input_cards(worker_result.get("public_report"), cards)
                ):
                    goal = self._mark_goal_blocked(goal_id, "worker_protocol_error")
                    self._send_json(
                        {
                            "error": "worker_protocol_error",
                            "goal": goal.to_public_dict(),
                            "worker_result": {
                                "status": "failed",
                                "command": "finalize_report",
                                "error": "worker_protocol_error",
                            },
                        },
                        HTTPStatus.BAD_GATEWAY,
                    )
                    return
                report = worker_result.get("public_report", {})
                report_status = report.get("status", "") if isinstance(report, dict) else ""
                if worker_status != "ok" or str(report_status) != "ok":
                    goal = self._mark_goal_blocked(goal_id, "final_report_failed")
                    self._send_json({"error": "final_report_failed", "goal": goal.to_public_dict()}, HTTPStatus.BAD_GATEWAY)
                    return
                goal_store.append_public_event(
                    goal_id,
                    "final_report_ready",
                    {
                        "worker_status": str(worker_result.get("status", "unknown")),
                        "command": "finalize_report",
                        "public_output_type": str(worker_result.get("public_output_type", "")),
                        "public_report": report,
                    },
                )
                goal = goal_store.update_goal(goal_id, status="completed", phase="completed", blocked_reason=None)
                audit("final_report", goal_id=goal_id, status="completed", client=self.client_address[0])
            except RemoteWorkerError as exc:
                goal = self._mark_goal_blocked(goal_id, exc.code)
                status = HTTPStatus.SERVICE_UNAVAILABLE if exc.code == "worker_unavailable" else HTTPStatus.BAD_GATEWAY
                self._send_json({"error": exc.code, "goal": goal.to_public_dict()}, status)
                return
            except ValueError:
                goal = self._mark_goal_blocked(goal_id, "release_validation_failed")
                self._send_json({"error": "release_validation_failed", "goal": goal.to_public_dict()}, HTTPStatus.BAD_GATEWAY)
                return

            # Defense-in-depth: validate the ENTIRE worker_result envelope (not
            # just its known public_* sub-objects), then forward only the
            # allowlisted public-contract fields to the browser, so no unexpected
            # extra key can smuggle private data even if validation has a gap.
            try:
                validate_public_payload(worker_result)
            except PublicReleaseError:
                goal = self._mark_goal_blocked(goal_id, "release_validation_failed")
                self._send_json({"error": "release_validation_failed", "goal": goal.to_public_dict()}, HTTPStatus.BAD_GATEWAY)
                return
            self._send_json({"goal": goal.to_public_dict(), "worker_result": _public_worker_result_view(worker_result)})

        def _handle_acknowledge_data_review(self, path: str) -> None:
            if not self._is_authorized():
                self._send_json({"error": "unauthorized"}, HTTPStatus.UNAUTHORIZED)
                return
            goal_id = self._goal_id_from_path(path, suffix="/acknowledge-data-review")
            if goal_id is None:
                self._send_json({"error": "invalid_goal_id"}, HTTPStatus.BAD_REQUEST)
                return
            try:
                payload = self._read_json_body()
                reason = str(payload["reason"]).strip()
                event = goal_store.acknowledge_data_preflight_review(goal_id, reason=reason)
                goal = goal_store.load_goal(goal_id)
            except KeyError:
                self._send_json({"error": "bad_request"}, HTTPStatus.BAD_REQUEST)
                return
            except PublicReleaseError:
                self._send_json({"error": "public_payload_rejected"}, HTTPStatus.BAD_REQUEST)
                return
            except ValueError as exc:
                code = str(exc)
                if code.startswith("invalid_goal_id"):
                    self._send_json({"error": "invalid_goal_id"}, HTTPStatus.BAD_REQUEST)
                    return
                if code in {
                    "data_preflight_required",
                    "data_preflight_review_not_required",
                    "review_reason_required",
                    "goal_blocked",
                    "goal_completed",
                }:
                    self._send_json({"error": code}, HTTPStatus.CONFLICT)
                    return
                self._send_json({"error": "bad_request"}, HTTPStatus.BAD_REQUEST)
                return
            except json.JSONDecodeError:
                self._send_json({"error": "bad_request"}, HTTPStatus.BAD_REQUEST)
                return
            self._send_json({"goal": goal.to_public_dict(), "event": event.to_public_dict()})

        def _handle_resume_goal(self, path: str) -> None:
            if not self._is_authorized():
                self._send_json({"error": "unauthorized"}, HTTPStatus.UNAUTHORIZED)
                return
            goal_id = self._goal_id_from_path(path, suffix="/resume")
            if goal_id is None:
                self._send_json({"error": "invalid_goal_id"}, HTTPStatus.BAD_REQUEST)
                return
            try:
                payload = self._read_json_body()
                target_phase = str(payload["target_phase"]).strip()
                reason = str(payload["reason"]).strip()
                if not target_phase or not reason:
                    raise ValueError("bad_request")
                goal = goal_store.resume_goal(goal_id, target_phase=target_phase, reason=reason)
            except KeyError:
                self._send_json({"error": "bad_request"}, HTTPStatus.BAD_REQUEST)
                return
            except ValueError as exc:
                code = str(exc)
                if code.startswith("invalid_goal_id"):
                    self._send_json({"error": "invalid_goal_id"}, HTTPStatus.BAD_REQUEST)
                    return
                if code in {"goal_not_blocked", "invalid_resume_target", "approval_required"}:
                    self._send_json({"error": code}, HTTPStatus.CONFLICT)
                    return
                self._send_json({"error": "bad_request"}, HTTPStatus.BAD_REQUEST)
                return
            except json.JSONDecodeError:
                self._send_json({"error": "bad_request"}, HTTPStatus.BAD_REQUEST)
                return
            self._send_json({"goal": goal.to_public_dict()})

        def _mark_goal_blocked(self, goal_id: str, reason: str):
            # Worker/transport error codes (e.g. worker_unauthorized, worker_http_502)
            # are NOT registered public event types; using one verbatim as an
            # event_type raised PublicReleaseError inside append_public_event and
            # crashed the handler. Sanitize the reason, map unknown codes to a
            # registered block event, and make recording best-effort so it can
            # never raise out of an except block and desync the goal. The precise
            # (sanitized) reason stays authoritative on the goal + event payload.
            clean_reason = reason if _SAFE_REASON_RE.fullmatch(reason or "") else "worker_error"
            goal = goal_store.update_goal(goal_id, status="blocked", phase="blocked", blocked_reason=clean_reason)
            event_type = clean_reason if clean_reason in _BLOCK_EVENT_TYPES else "worker_unavailable"
            try:
                goal_store.append_public_event(goal_id, event_type, {"reason": clean_reason})
            except Exception:
                pass
            audit("goal_blocked", goal_id=goal_id, reason=clean_reason, client=self.client_address[0])
            return goal

        def _read_json_body(self) -> dict[str, Any]:
            length = validated_content_length(self.headers.get("Content-Length"))
            raw = self.rfile.read(length).decode("utf-8")
            # [SECURITY][Risk:High][Scope:csrf]
            # Require application/json. A browser cross-site form can only send
            # text/plain / urlencoded / multipart as a "simple request" (no CORS
            # preflight), so enforcing JSON blocks form-based CSRF on these
            # state-changing endpoints. Checked BEFORE the empty-body shortcut so a
            # zero/whitespace-body form (e.g. against finalize-report) cannot
            # bypass it. A body with no Content-Type at all is allowed only when it
            # is empty (no forgeable content rides along).
            media_type = self.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
            if media_type and media_type != "application/json":
                raise ValueError("content_type_must_be_application_json")
            if not raw.strip():
                return {}
            if media_type != "application/json":
                raise ValueError("content_type_must_be_application_json")
            parsed = json.loads(raw)
            if not isinstance(parsed, dict):
                raise ValueError("request body must be a JSON object")
            return parsed

        def _resolve_trace_path(self, trace_id: str) -> Path | None:
            if not TRACE_ID_RE.fullmatch(trace_id):
                return None
            trace_path = (root / trace_id / "trace.jsonl").resolve()
            if not _is_relative_to(trace_path, root):
                return None
            return trace_path

        def _goal_id_from_path(self, path: str, *, suffix: str) -> str | None:
            goal_id = unquote(path.removeprefix("/api/goals/").removesuffix(suffix))
            if not GOAL_ID_RE.fullmatch(goal_id):
                return None
            return goal_id

        def _is_authorized(self) -> bool:
            expected = os.environ.get("PI_AGENT_WEB_TOKEN")
            if not expected:
                return True
            client_ip = self.client_address[0]
            # During a lockout every attempt fails regardless of the token, so a
            # brute-forcer cannot make progress within the window.
            if auth_throttle.is_locked(client_ip):
                audit("web_auth_locked", client=client_ip)
                return False
            auth = self.headers.get("Authorization", "")
            token = self.headers.get("X-PI-Agent-Token", "")
            # Constant-time comparison to avoid leaking the token via timing.
            ok = hmac.compare_digest(auth, f"Bearer {expected}") or hmac.compare_digest(token, expected)
            if ok:
                auth_throttle.register_success(client_ip)
            else:
                auth_throttle.register_failure(client_ip)
                # Log only the path (no query string) so a future query param
                # never lands raw in the audit log.
                audit("web_auth_denied", client=client_ip, path=urlparse(self.path).path[:128])
            return ok

        # [SECURITY][Risk:Medium][Scope:browser_hardening]
        # Sent on every response. The CSP keeps the operator console to
        # same-origin scripts/connections (the Vite bundle has no inline script;
        # React inline style attributes need style 'unsafe-inline'; the favicon
        # is a data: URI). frame-ancestors/X-Frame-Options block clickjacking.
        SECURITY_HEADERS = {
            "X-Content-Type-Options": "nosniff",
            "X-Frame-Options": "DENY",
            "Referrer-Policy": "no-referrer",
            "Content-Security-Policy": (
                "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
                "script-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'none'; "
                "frame-ancestors 'none'"
            ),
        }

        def _apply_security_headers(self) -> None:
            for name, value in self.SECURITY_HEADERS.items():
                self.send_header(name, value)

        def _send_file(self, path: Path, content_type: str) -> None:
            if not path.exists():
                self._send_json({"error": "static_file_not_found"}, HTTPStatus.NOT_FOUND)
                return
            data = path.read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self._apply_security_headers()
            self.end_headers()
            self.wfile.write(data)

        def _send_static_asset(self, request_path: str) -> None:
            relative = unquote(request_path.removeprefix("/static/"))
            candidate = (STATIC_DIR / relative).resolve()
            # [SECURITY][Risk:High][Scope:static_assets]
            # Vite emits nested hashed assets under /static/assets. Keep the
            # resolved-path guard so arbitrary /static/../ requests cannot read
            # Python source, run artifacts, or local private files.
            if not _is_relative_to(candidate, STATIC_DIR) or not candidate.is_file():
                self._send_json({"error": "static_file_not_found"}, HTTPStatus.NOT_FOUND)
                return
            content_type = mimetypes.guess_type(candidate.name)[0] or "application/octet-stream"
            if candidate.suffix == ".js":
                content_type = "text/javascript"
            self._send_file(candidate, content_type)

        def _send_json(self, payload: dict[str, Any], status: HTTPStatus = HTTPStatus.OK) -> None:
            data = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(data)))
            self._apply_security_headers()
            self.end_headers()
            self.wfile.write(data)

    return CoScientistHandler


def run_server(host: str = "127.0.0.1", port: int = 8765, output_root: str | Path = "runs/coscientist_demo") -> None:
    """Run the local web demo server until interrupted."""

    validate_web_bind_security(host)
    handler = make_handler(output_root)
    server = ThreadingHTTPServer((host, port), handler)
    tls_on = maybe_wrap_server_socket(server, "PI_AGENT_WEB")
    scheme = "https" if tls_on else "http"
    print(f"PI Agent Co-Scientist web demo: {scheme}://{host}:{port}")
    print("Press Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping PI Agent Co-Scientist web demo.")
    finally:
        server.server_close()
