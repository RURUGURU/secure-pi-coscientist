from __future__ import annotations

from pi_agent.schemas.messages import AgentMessage


def create_objective(trace_id: str, case: str) -> AgentMessage:
    """Create the PI objective for a local co-scientist run."""

    return AgentMessage(
        trace_id=trace_id,
        sender="pi_agent",
        recipient="ideator_agent",
        content=(
            "Create one safe, testable toy research hypothesis that demonstrates "
            "a co-scientist workflow. Do not use patient data or real images."
        ),
        metadata={"case": case},
    )
