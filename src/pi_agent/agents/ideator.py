from __future__ import annotations

from pi_agent.llm.base import LLMBackend, LLMRequest
from pi_agent.schemas.messages import AgentMessage


def propose_hypothesis(objective: AgentMessage, backend: LLMBackend, round_name: str = "v1") -> AgentMessage:
    """Produce one hypothesis for the requested demo case."""

    case = str(objective.metadata.get("case", "safe_demo"))
    if case not in {"safe_demo", "phi_leak"}:
        raise ValueError(f"Unknown demo case: {case}")

    role = "ideator_v1" if round_name == "v1" else "ideator_v2"
    prompt = (
        f"Case: {case}\n"
        f"Round: {round_name}\n"
        f"PI objective: {objective.content}\n"
        "Return one concise hypothesis for a co-scientist workflow demo."
    )
    content = backend.generate(LLMRequest(role=role, prompt=prompt, metadata={"case": case}))

    return AgentMessage(
        trace_id=objective.trace_id,
        sender="ideator_agent",
        recipient="sentinel_agent",
        content=content,
        metadata={"case": case, "round": round_name, "backend": backend.name},
    )


def revise_hypothesis(hypothesis: AgentMessage, critique: AgentMessage, backend: LLMBackend) -> AgentMessage:
    """Revise an approved hypothesis after Critic feedback."""

    case = str(hypothesis.metadata.get("case", "safe_demo"))
    prompt = (
        f"Case: {case}\n"
        f"Original hypothesis: {hypothesis.content}\n"
        f"Critic feedback: {critique.content}\n"
        "Return a revised hypothesis for the same safe local demo."
    )
    content = backend.generate(LLMRequest(role="ideator_v2", prompt=prompt, metadata={"case": case}))
    return AgentMessage(
        trace_id=hypothesis.trace_id,
        sender="ideator_agent",
        recipient="sentinel_agent",
        content=content,
        metadata={"case": case, "round": "v2", "backend": backend.name},
    )
