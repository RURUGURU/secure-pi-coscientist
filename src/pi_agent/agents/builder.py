from __future__ import annotations

from pi_agent.schemas.messages import AgentMessage, ToyExperimentSpec


def build_toy_experiment(hypothesis: AgentMessage, critique: AgentMessage) -> ToyExperimentSpec:
    """Convert an accepted hypothesis into a deterministic toy experiment."""

    if critique.metadata.get("decision") != "accept":
        raise ValueError("Builder requires an accepted critic review")

    # [QC][Invariant:demo_scope]
    # The MVP builder returns a data-free spec instead of arbitrary generated
    # code. This keeps the first co-scientist demo deterministic and auditable.
    return ToyExperimentSpec(
        trace_id=hypothesis.trace_id,
        name="toy_coscientist_review_loop",
        hypothesis=hypothesis.content,
        steps=[
            "record_pi_objective",
            "record_hypothesis",
            "record_critic_acceptance",
            "write_toy_artifact",
        ],
    )
