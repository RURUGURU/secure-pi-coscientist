from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Any

from pi_agent.contracts.release import PublicReleaseError, validate_public_payload


EVENT_CONTRACT_VERSION = "pi_agent_goal_events.v1"
GOAL_ID_RE = re.compile(r"^goal-[0-9a-f]{12}$")


@dataclass(frozen=True)
class EventSpec:
    """Stable public event schema consumed by user-facing frontends."""

    event_type: str
    required_payload_keys: tuple[str, ...]


EVENT_SPECS: tuple[EventSpec, ...] = (
    EventSpec("goal_created", ("title", "objective")),
    EventSpec(
        "step_proposed",
        (
            "step_id",
            "command",
            "command_args",
            "evidence_refs",
            "normalized_args_hash",
            "proposal_hash",
            "summary",
            "expires_at_unix",
        ),
    ),
    EventSpec("human_approval_required", ("step_id", "proposal_hash")),
    EventSpec("proposal_approved", ("step_id", "proposal_hash")),
    EventSpec("step_started", ("step_id",)),
    EventSpec("step_result_card", ("step_id", "worker_status", "command", "public_output_type", "public_card")),
    EventSpec("data_preflight_review_acknowledged", ("preflight_event_id", "preflight_status", "reason")),
    EventSpec("llm_public_event", ("step_id", "command", "public_event", "evidence_refs")),
    EventSpec("llm_unavailable", ("step_id", "command", "worker_status")),
    EventSpec("insufficient_evidence", ("reason",)),
    EventSpec("release_validation_failed", ("reason",)),
    EventSpec("worker_unavailable", ("reason",)),
    EventSpec("worker_protocol_error", ("reason",)),
    EventSpec("worker_step_failed", ("reason",)),
    EventSpec("worker_step_blocked", ("reason",)),
    EventSpec("final_report_ready", ("worker_status", "command", "public_output_type", "public_report")),
    EventSpec("final_report_failed", ("reason",)),
    EventSpec("goal_resumed", ("target_phase", "reason", "previous_blocked_reason")),
    # Generic blocked-goal event for worker/transport error codes that are not
    # themselves specific public event types (prevents handler crash on 401/403/5xx).
    EventSpec("goal_blocked", ("reason",)),
)

EVENT_SPECS_BY_TYPE = {spec.event_type: spec for spec in EVENT_SPECS}
FRONTEND_EVENT_TYPES = tuple(spec.event_type for spec in EVENT_SPECS)


def event_contract_schema() -> dict[str, Any]:
    """Return a JSON-safe event contract description for frontend adapters."""

    return {
        "version": EVENT_CONTRACT_VERSION,
        "events": [
            {
                "event_type": spec.event_type,
                "required_payload_keys": list(spec.required_payload_keys),
                "allowed_payload_keys": list(spec.required_payload_keys),
            }
            for spec in EVENT_SPECS
        ],
    }


def validate_public_event_dict(event: dict[str, Any]) -> None:
    """Validate a public event envelope and its stable event-specific payload."""

    validate_public_payload(event)
    event_id = str(event.get("event_id", ""))
    goal_id = str(event.get("goal_id", ""))
    event_type = str(event.get("event_type", ""))
    seq = event.get("seq")
    public_payload = event.get("public_payload")

    if not GOAL_ID_RE.fullmatch(goal_id):
        raise PublicReleaseError("public_event_contract:invalid_goal_id")
    if not isinstance(seq, int) or isinstance(seq, bool) or seq <= 0:
        raise PublicReleaseError("public_event_contract:invalid_seq")
    expected_event_id = f"{goal_id}-event-{seq:06d}"
    if event_id != expected_event_id:
        raise PublicReleaseError("public_event_contract:invalid_event_id")
    if event_type not in EVENT_SPECS_BY_TYPE:
        raise PublicReleaseError(f"public_event_contract:unknown_event_type:{event_type}")
    if not isinstance(public_payload, dict):
        raise PublicReleaseError("public_event_contract:public_payload_not_object")

    spec = EVENT_SPECS_BY_TYPE[event_type]
    required = set(spec.required_payload_keys)
    actual = set(str(key) for key in public_payload)
    missing = sorted(required.difference(actual))
    extra = sorted(actual.difference(required))
    if missing:
        raise PublicReleaseError(f"public_event_contract:missing_payload_keys:{event_type}:{','.join(missing)}")
    if extra:
        raise PublicReleaseError(f"public_event_contract:unknown_payload_keys:{event_type}:{','.join(extra)}")
