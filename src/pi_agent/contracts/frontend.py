from __future__ import annotations

from typing import Any

from pi_agent.contracts.events import FRONTEND_EVENT_TYPES, event_contract_schema


STABLE_FRONTEND_API_PATHS = (
    "GET /api/health",
    "GET /api/worker/check",
    "GET /api/frontend-contract",
    "GET /api/goals?limit={n}",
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

FRONTEND_STACK_OPTIONS = (
    {
        "name": "react_vite_operator_console",
        "status": "current",
        "scope": "primary Web UI, chat console, goal review, approval, report review",
    },
    {
        "name": "stdlib_reference_api_server",
        "status": "current",
        "scope": "Python stdlib HTTP server that serves the built React app and stable goal/event API",
    },
    {
        "name": "assistant_ui",
        "status": "future",
        "scope": "optional React chat component library if the console needs external UI primitives",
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
        "event_contract": event_contract_schema(),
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
