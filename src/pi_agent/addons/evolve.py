from __future__ import annotations

from pi_agent.addons.base import AddonResult
from pi_agent.agents.ideator import revise_hypothesis
from pi_agent.harness.context import RunContext
from pi_agent.llm.base import LLMBackend, LLMBackendError
from pi_agent.schemas.messages import AgentMessage


class EvolveAddon:
    """One-step hypothesis evolution addon mapped to Co-Scientist evolution."""

    name = "evolve"

    def __init__(self, backend: LLMBackend) -> None:
        self.backend = backend

    def run(self, context: RunContext, payload: dict[str, object]) -> AddonResult:
        hypothesis = payload["hypothesis"]
        critique = payload["critique"]
        if not isinstance(hypothesis, AgentMessage) or not isinstance(critique, AgentMessage):
            raise TypeError("EvolveAddon requires AgentMessage hypothesis and critique")
        return self.evolve(context, hypothesis, critique)

    def evolve(self, context: RunContext, hypothesis: AgentMessage, critique: AgentMessage) -> AddonResult:
        try:
            evolved = revise_hypothesis(hypothesis, critique, self.backend)
        except LLMBackendError as exc:
            context.add_capability_status(self.name, "llama_cpp_unavailable", "evolve")
            return AddonResult(status="llama_cpp_unavailable", payload={"reason": str(exc), "stage": "evolve"})

        context.add_capability_status(self.name, "ok", "evolve")
        return AddonResult(status="ok", payload={"hypothesis": evolved})
