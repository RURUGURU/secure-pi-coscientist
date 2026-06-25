from __future__ import annotations

from pathlib import Path

from pi_agent.addons.evolve import EvolveAddon
from pi_agent.addons.llm import LLMAddon
from pi_agent.addons.review import ReviewAddon
from pi_agent.addons.runner_reporter import RunnerReporterAddon
from pi_agent.addons.sentinel import SentinelAddon
from pi_agent.agents.pi import create_objective
from pi_agent.harness.context import RunContext, create_run_context
from pi_agent.harness.trace import append_trace
from pi_agent.llm.base import LLMBackend
from pi_agent.llm.factory import resolve_backend
from pi_agent.security.sentinel import inspect_message
from pi_agent.schemas.messages import AgentMessage, CoScientistRunResult, ResearchCard, SentinelResult


def run_coscientist_demo(
    case: str,
    output_root: str | Path = "runs/coscientist_demo",
    backend_name: str | None = None,
    *,
    backend: LLMBackend | None = None,
) -> CoScientistRunResult:
    """Run the PI-orchestrated local co-scientist workflow.

    The PI orchestrator owns ordering only. LLM generation, Sentinel guardrail,
    review/evolution, and run/report finalization are delegated to capabilities.
    """

    backend = backend or resolve_backend(backend_name)
    context = create_run_context(case=case, backend_name=backend.name, output_root=output_root)
    llm = LLMAddon(backend)
    sentinel = SentinelAddon()
    review = ReviewAddon(backend)
    evolve = EvolveAddon(backend)
    runner_reporter = RunnerReporterAddon()

    objective = create_objective(context.trace_id, case)
    objective_sentinel = inspect_message(objective.content)
    append_trace(context.trace_path, "pi_objective", _redacted_objective(objective, objective_sentinel.redacted_content))
    if not objective_sentinel.is_allowed:
        context.add_capability_status(sentinel.name, "blocked", "objective")
        append_trace(context.trace_path, "sentinel_v1", objective_sentinel)
        return runner_reporter.finalize_blocked(context, "blocked_by_sentinel_v1", objective_sentinel)

    v1 = llm.run(
        context,
        {
            "role": "ideator_v1",
            "prompt": _ideator_prompt(objective, "v1"),
            "metadata": {"case": case},
        },
    )
    if v1.status != "ok":
        return runner_reporter.finalize_backend_unavailable(context, str(v1.payload.get("reason", v1.status)))

    hypothesis_v1 = _make_hypothesis_message(
        context,
        content=str(v1.payload["content"]),
        round_name="v1",
        objective=objective.content,
        review_verdict="pending",
        next_action="sentinel_review",
    )
    sentinel_v1 = sentinel.run(context, {"stage": "v1", "event_name": "hypothesis_v1", "message": hypothesis_v1})
    sentinel_v1_result = _expect_sentinel(sentinel_v1.payload["sentinel"])
    if sentinel_v1.status == "blocked":
        return runner_reporter.finalize_blocked(context, "blocked_by_sentinel_v1", sentinel_v1_result)

    review_result = review.review(context, hypothesis_v1)
    if review_result.status != "ok":
        return runner_reporter.finalize_backend_unavailable(
            context, str(review_result.payload.get("reason", review_result.status))
        )
    critique = _expect_message(review_result.payload["critique"], "critique")

    evolved = evolve.evolve(context, hypothesis_v1, critique)
    if evolved.status != "ok":
        return runner_reporter.finalize_backend_unavailable(context, str(evolved.payload.get("reason", evolved.status)))
    hypothesis_v2_raw = _expect_message(evolved.payload["hypothesis"], "hypothesis_v2")
    hypothesis_v2 = _make_hypothesis_message(
        context,
        content=hypothesis_v2_raw.content,
        round_name="v2",
        objective=objective.content,
        review_verdict=str(critique.metadata.get("decision", "accept")),
        next_action="toy_experiment",
    )

    sentinel_v2 = sentinel.run(context, {"stage": "v2", "event_name": "hypothesis_v2", "message": hypothesis_v2})
    sentinel_v2_result = _expect_sentinel(sentinel_v2.payload["sentinel"])
    if sentinel_v2.status == "blocked":
        return runner_reporter.finalize_blocked(context, "blocked_by_sentinel_v2", sentinel_v2_result)

    return runner_reporter.run_and_finalize(context, hypothesis_v2, critique, sentinel_v2_result)


def _ideator_prompt(objective: AgentMessage, round_name: str) -> str:
    return (
        f"Case: {objective.metadata.get('case', 'safe_demo')}\n"
        f"Round: {round_name}\n"
        f"PI objective: {objective.content}\n"
        "Return one concise hypothesis for a co-scientist workflow demo."
    )


def _make_hypothesis_message(
    context: RunContext,
    *,
    content: str,
    round_name: str,
    objective: str,
    review_verdict: str,
    next_action: str,
) -> AgentMessage:
    card = ResearchCard(
        trace_id=context.trace_id,
        round_name=round_name,
        objective=objective,
        hypothesis=content,
        assumptions=["synthetic demo only", "no patient data"],
        evidence_refs=[],
        safety_flags=["synthetic_demo", "no_patient_data"],
        review_verdict=review_verdict,
        next_action=next_action,
    )
    return AgentMessage(
        trace_id=context.trace_id,
        sender="ideator_agent",
        recipient="sentinel_agent",
        content=content,
        metadata={
            "case": context.case,
            "round": round_name,
            "backend": context.backend_name,
            "research_card": card.to_dict(),
        },
    )


def _expect_message(value: object, name: str) -> AgentMessage:
    if not isinstance(value, AgentMessage):
        raise TypeError(f"Expected {name} to be AgentMessage")
    return value


def _expect_sentinel(value: object) -> SentinelResult:
    if not isinstance(value, SentinelResult):
        raise TypeError("Expected sentinel payload to be SentinelResult")
    return value


def _redacted_objective(message: AgentMessage, redacted_content: str) -> AgentMessage:
    return AgentMessage(
        trace_id=message.trace_id,
        sender=message.sender,
        recipient=message.recipient,
        content=redacted_content,
        metadata=message.metadata,
    )
