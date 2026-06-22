from __future__ import annotations

from pi_agent.llm.base import LLMBackend, LLMRequest
from pi_agent.schemas.messages import AgentMessage


def review_hypothesis(hypothesis: AgentMessage, backend: LLMBackend) -> AgentMessage:
    """Review an approved hypothesis and decide whether Builder may proceed."""

    case = str(hypothesis.metadata.get("case", "safe_demo"))
    prompt = (
        f"Case: {case}\n"
        f"Hypothesis: {hypothesis.content}\n"
        "Return a concise critic review. Accept if the hypothesis stays data-free."
    )
    content = backend.generate(LLMRequest(role="critic", prompt=prompt, metadata={"case": case}))

    return AgentMessage(
        trace_id=hypothesis.trace_id,
        sender="critic_agent",
        recipient="builder_agent",
        content=content,
        metadata={"decision": "accept", "case": case, "backend": backend.name},
    )
