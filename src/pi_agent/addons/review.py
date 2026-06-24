from __future__ import annotations

from pi_agent.addons.base import AddonResult
from pi_agent.agents.critic import review_hypothesis
from pi_agent.harness.context import RunContext
from pi_agent.harness.trace import append_trace
from pi_agent.llm.base import LLMBackend, LLMBackendError
from pi_agent.schemas.messages import AgentMessage
from pi_agent.security.sentinel import inspect_message


class ReviewAddon:
    """Critic review addon mapped to Co-Scientist reflection."""

    name = "review"

    def __init__(self, backend: LLMBackend) -> None:
        self.backend = backend

    def run(self, context: RunContext, payload: dict[str, object]) -> AddonResult:
        hypothesis = payload["hypothesis"]
        if not isinstance(hypothesis, AgentMessage):
            raise TypeError("ReviewAddon requires an AgentMessage hypothesis")
        return self.review(context, hypothesis)

    def review(self, context: RunContext, hypothesis: AgentMessage) -> AddonResult:
        try:
            critique = review_hypothesis(hypothesis, self.backend)
        except LLMBackendError as exc:
            context.add_capability_status(self.name, "llama_cpp_unavailable", "review")
            return AddonResult(status="llama_cpp_unavailable", payload={"reason": str(exc), "stage": "review"})

        sentinel = inspect_message(critique.content)
        if not sentinel.is_allowed:
            critique = AgentMessage(
                trace_id=critique.trace_id,
                sender=critique.sender,
                recipient=critique.recipient,
                content=sentinel.redacted_content,
                metadata={**critique.metadata, "sentinel_redacted": True},
            )
            append_trace(context.trace_path, "critic_review_sentinel", sentinel)
            context.add_capability_status(self.name, "redacted", "review")
        else:
            context.add_capability_status(self.name, "ok", "review")

        append_trace(context.trace_path, "critic_review", critique)
        return AddonResult(status="ok", payload={"critique": critique, "verdict": "accept"})
