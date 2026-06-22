from __future__ import annotations

from pi_agent.addons.base import AddonResult
from pi_agent.agents.critic import review_hypothesis
from pi_agent.agents.ideator import revise_hypothesis
from pi_agent.harness.context import RunContext
from pi_agent.harness.trace import append_trace
from pi_agent.llm.base import LLMBackend, LLMBackendError
from pi_agent.schemas.messages import AgentMessage


class ReviewEvolveAddon:
    """Critic review and one-step hypothesis evolution addon."""

    name = "review_evolve"

    def __init__(self, backend: LLMBackend) -> None:
        self.backend = backend

    def run(self, context: RunContext, payload: dict[str, object]) -> AddonResult:
        action = str(payload["action"])
        if action == "review":
            hypothesis = payload["hypothesis"]
            if not isinstance(hypothesis, AgentMessage):
                raise TypeError("ReviewEvolveAddon review requires an AgentMessage hypothesis")
            return self.review(context, hypothesis)
        if action == "evolve":
            hypothesis = payload["hypothesis"]
            critique = payload["critique"]
            if not isinstance(hypothesis, AgentMessage) or not isinstance(critique, AgentMessage):
                raise TypeError("ReviewEvolveAddon evolve requires AgentMessage hypothesis and critique")
            return self.evolve(context, hypothesis, critique)
        raise ValueError(f"Unknown review_evolve action: {action}")

    def review(self, context: RunContext, hypothesis: AgentMessage) -> AddonResult:
        try:
            critique = review_hypothesis(hypothesis, self.backend)
        except LLMBackendError as exc:
            context.add_addon_status(self.name, "llama_cpp_unavailable", "review")
            return AddonResult(status="llama_cpp_unavailable", payload={"reason": str(exc), "stage": "review"})

        append_trace(context.trace_path, "critic_review", critique)
        context.add_addon_status(self.name, "ok", "review")
        return AddonResult(status="ok", payload={"critique": critique})

    def evolve(self, context: RunContext, hypothesis: AgentMessage, critique: AgentMessage) -> AddonResult:
        try:
            evolved = revise_hypothesis(hypothesis, critique, self.backend)
        except LLMBackendError as exc:
            context.add_addon_status(self.name, "llama_cpp_unavailable", "evolve")
            return AddonResult(status="llama_cpp_unavailable", payload={"reason": str(exc), "stage": "evolve"})

        context.add_addon_status(self.name, "ok", "evolve")
        return AddonResult(status="ok", payload={"hypothesis": evolved})
