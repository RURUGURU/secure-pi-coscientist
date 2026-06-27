from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class CommandSpec:
    """Public command metadata accepted by the PC2 worker.

    The registry is intentionally declarative. The worker can reject unknown
    commands before dispatch, and PC1 can reason about whether a step needs
    local LLM availability or human approval.
    """

    name: str
    uses_llm: bool
    reads_private_data: bool
    requires_approval: bool
    public_output_type: str
    description: str


_COMMANDS: dict[str, CommandSpec] = {
    "analyze_data": CommandSpec(
        name="analyze_data",
        uses_llm=False,
        reads_private_data=True,
        requires_approval=False,
        public_output_type="DataAnalysisCard",
        description="Run local dataset preflight checks without releasing rows or paths.",
    ),
    "check_split_leakage": CommandSpec(
        name="check_split_leakage",
        uses_llm=False,
        reads_private_data=True,
        requires_approval=False,
        public_output_type="DataAnalysisCard",
        description="Check patient and duplicate-image leakage across splits.",
    ),
    "analyze_metrics": CommandSpec(
        name="analyze_metrics",
        uses_llm=False,
        reads_private_data=True,
        requires_approval=False,
        public_output_type="DataAnalysisCard",
        description="Summarize aggregate experiment metrics.",
    ),
    "analyze_errors": CommandSpec(
        name="analyze_errors",
        uses_llm=False,
        # Aggregates PC1-supplied counts; no manifest/metrics path is resolved for
        # this command, so it does not read a private registry file. The flag must
        # reflect that rather than over-claim private access to governance review.
        reads_private_data=False,
        requires_approval=False,
        public_output_type="DataAnalysisCard",
        description="Summarize aggregate error counts with small-cell suppression.",
    ),
    "analyze_class_balance": CommandSpec(
        name="analyze_class_balance",
        uses_llm=False,
        reads_private_data=True,
        requires_approval=False,
        public_output_type="DataAnalysisCard",
        description="Summarize aggregate label distribution and imbalance without rows or paths.",
    ),
    "analyze_subgroup_metrics": CommandSpec(
        name="analyze_subgroup_metrics",
        uses_llm=False,
        reads_private_data=True,
        requires_approval=False,
        public_output_type="DataAnalysisCard",
        description="Summarize aggregate subgroup metric gaps with small-cell suppression.",
    ),
    "draft_model_card": CommandSpec(
        name="draft_model_card",
        uses_llm=False,
        reads_private_data=True,
        requires_approval=False,
        public_output_type="DataAnalysisCard",
        description="Draft a public model-card style summary from aggregate dataset and metric registries.",
    ),
    "propose_hypothesis": CommandSpec(
        name="propose_hypothesis",
        uses_llm=True,
        reads_private_data=False,
        requires_approval=False,
        public_output_type="PublicEventEnvelope",
        description="Ask the local LLM to propose a research hypothesis.",
    ),
    "review_plan": CommandSpec(
        name="review_plan",
        uses_llm=True,
        reads_private_data=False,
        requires_approval=False,
        public_output_type="PublicEventEnvelope",
        description="Ask the local LLM to critique the current plan.",
    ),
    "evolve_plan": CommandSpec(
        name="evolve_plan",
        uses_llm=True,
        reads_private_data=False,
        requires_approval=False,
        public_output_type="PublicEventEnvelope",
        description="Ask the local LLM to revise the plan after review.",
    ),
    "run_approved_step": CommandSpec(
        name="run_approved_step",
        uses_llm=False,
        reads_private_data=True,
        requires_approval=True,
        public_output_type="PublicEventEnvelope",
        description="Run an approved local experiment step on PC2.",
    ),
    "finalize_report": CommandSpec(
        name="finalize_report",
        uses_llm=False,
        reads_private_data=False,
        requires_approval=False,
        public_output_type="PublicReportCard",
        description="Finalize a public report from validated public cards.",
    ),
}


def get_command_spec(name: str) -> CommandSpec:
    try:
        return _COMMANDS[name]
    except KeyError as exc:
        raise KeyError(f"unknown_worker_command: {name}") from exc


def list_command_specs() -> tuple[CommandSpec, ...]:
    return tuple(_COMMANDS.values())
