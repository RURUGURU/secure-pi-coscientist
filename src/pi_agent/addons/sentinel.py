from __future__ import annotations

from pi_agent.addons.base import AddonResult
from pi_agent.harness.context import RunContext
from pi_agent.harness.trace import append_trace
from pi_agent.schemas.messages import AgentMessage
from pi_agent.security.sentinel import inspect_message


def _redact_metadata(value: object, original: str, redacted: str) -> object:
    if isinstance(value, str):
        return value.replace(original, redacted)
    if isinstance(value, list):
        return [_redact_metadata(item, original, redacted) for item in value]
    if isinstance(value, dict):
        return {key: _redact_metadata(item, original, redacted) for key, item in value.items()}
    return value


def _redacted_message(message: AgentMessage, content: str) -> AgentMessage:
    metadata = _redact_metadata(message.metadata, message.content, content)
    if not isinstance(metadata, dict):
        metadata = {}
    return AgentMessage(
        trace_id=message.trace_id,
        sender=message.sender,
        recipient=message.recipient,
        content=content,
        metadata=metadata,
    )


class SentinelAddon:
    """Guardrail addon that blocks and redacts PHI-like text."""

    name = "sentinel"

    def run(self, context: RunContext, payload: dict[str, object]) -> AddonResult:
        stage = str(payload["stage"])
        event_name = str(payload["event_name"])
        message = payload["message"]
        if not isinstance(message, AgentMessage):
            raise TypeError("SentinelAddon requires payload['message'] to be AgentMessage")

        sentinel = inspect_message(message.content)
        # [SECURITY][Risk:High][Scope:audit_log]
        # Persist only Sentinel-reviewed redacted content so trace artifacts do
        # not become a secondary leakage surface.
        append_trace(context.trace_path, event_name, _redacted_message(message, sentinel.redacted_content))
        append_trace(context.trace_path, f"sentinel_{stage}", sentinel)

        status = "allowed" if sentinel.is_allowed else "blocked"
        context.add_capability_status(self.name, status, stage)
        return AddonResult(
            status=status,
            payload={"sentinel": sentinel, "message": message, "redacted_content": sentinel.redacted_content},
            blocked_terms=sentinel.blocked_terms,
        )
