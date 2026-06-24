from __future__ import annotations

from typing import Any


STABLE_FRONTEND_API_PATHS = (
    "GET /api/health",
    "GET /api/frontend-contract",
    "POST /api/goals",
    "GET /api/goals/{goal_id}/events?cursor={seq}",
    "POST /api/goals/{goal_id}/messages",
    "POST /api/goals/{goal_id}/approve-proposal",
    "POST /api/goals/{goal_id}/run-approved-step",
    "POST /api/goals/{goal_id}/acknowledge-data-review",
    "POST /api/goals/{goal_id}/finalize-report",
    "POST /api/goals/{goal_id}/resume",
)

COMPATIBILITY_API_PATHS = (
    "POST /api/run",
    "GET /api/trace/{trace_id}",
)

FRONTEND_EVENT_TYPES = (
    "goal_created",
    "step_proposed",
    "human_approval_required",
    "proposal_approved",
    "step_started",
    "step_result_card",
    "data_preflight_review_acknowledged",
    "llm_public_event",
    "llm_unavailable",
    "insufficient_evidence",
    "release_validation_failed",
    "worker_unavailable",
    "worker_protocol_error",
    "worker_step_failed",
    "worker_step_blocked",
    "final_report_ready",
    "final_report_failed",
    "goal_resumed",
)

FRONTEND_STACK_OPTIONS = (
    {
        "name": "stdlib_operator_console",
        "status": "current",
        "scope": "reference Web UI, goal review, approval, report review",
    },
    {
        "name": "assistant_ui",
        "status": "future",
        "scope": "React chat shell when a richer user-facing console is needed",
    },
    {
        "name": "ag_ui_event_bridge",
        "status": "future",
        "scope": "event protocol adapter for streaming agent/front-end integrations",
    },
    {
        "name": "copilotkit_ag_ui",
        "status": "future",
        "scope": "human-in-the-loop React controls after the event bridge exists",
    },
    {
        "name": "pi_coding_agent_extension",
        "status": "not_target",
        "scope": "Pi coding-agent extension ecosystem, not the Python secure worker harness",
    },
)


def frontend_contract() -> dict[str, Any]:
    """Return the public UI contract without local paths or private runtime state."""

    return {
        "contract": "pi_agent_frontend_contract.v1",
        "stable_frontend_api_paths": list(STABLE_FRONTEND_API_PATHS),
        "compatibility_api_paths": list(COMPATIBILITY_API_PATHS),
        "frontend_event_types": list(FRONTEND_EVENT_TYPES),
        "frontend_stack_options": list(FRONTEND_STACK_OPTIONS),
        "compatibility_api": {
            "enabled_by_default": False,
            "enable_env": "PI_AGENT_ENABLE_COMPAT_API=1",
            "purpose": "legacy trace and CLI loop checks only",
        },
        "privacy_boundary": {
            "frontend_receives": [
                "goal metadata",
                "proposal hash",
                "public event",
                "public DataAnalysisCard",
                "public report",
            ],
            "frontend_must_not_receive": [
                "private file path",
                "patient row",
                "worker token",
                "LLM server URL",
                "raw registry artifact",
            ],
        },
        "migration_notes": [
            "Build new chat UI against the goal/event API, not the compatibility trace API.",
            "Treat events as append-only messages and use cursor polling until a streaming adapter is added.",
            "Keep human approval as an explicit proposal_hash check before running a worker command.",
        ],
    }
