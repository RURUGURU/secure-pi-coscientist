from __future__ import annotations

from pathlib import Path

from pi_agent.addons.base import AddonResult
from pi_agent.agents.builder import build_toy_experiment
from pi_agent.agents.reporter import report_backend_unavailable, report_blocked, report_completed
from pi_agent.experiments.toy_runner import run_toy_experiment
from pi_agent.harness.artifacts import finalize_artifacts
from pi_agent.harness.context import RunContext
from pi_agent.harness.trace import append_trace
from pi_agent.schemas.messages import AgentMessage, CoScientistRunResult, SentinelResult


class RunnerReporterAddon:
    """Toy execution and final artifact/report addon."""

    name = "runner_reporter"

    def run(self, context: RunContext, payload: dict[str, object]) -> AddonResult:
        action = str(payload["action"])
        if action == "run_and_finalize":
            result = self.run_and_finalize(
                context,
                hypothesis=_expect_type(payload["hypothesis"], AgentMessage, "hypothesis"),
                critique=_expect_type(payload["critique"], AgentMessage, "critique"),
                sentinel=_expect_type(payload["sentinel"], SentinelResult, "sentinel"),
            )
            return AddonResult(status=result.status, payload={"result": result})
        if action == "finalize_blocked":
            result = self.finalize_blocked(
                context,
                status=str(payload["status"]),
                sentinel=_expect_type(payload["sentinel"], SentinelResult, "sentinel"),
            )
            return AddonResult(status=result.status, payload={"result": result}, blocked_terms=result.blocked_terms)
        if action == "finalize_backend_unavailable":
            result = self.finalize_backend_unavailable(context, reason=str(payload["reason"]))
            return AddonResult(status=result.status, payload={"result": result})
        raise ValueError(f"Unknown runner_reporter action: {action}")

    def finalize_blocked(self, context: RunContext, status: str, sentinel: SentinelResult) -> CoScientistRunResult:
        context.add_capability_status(self.name, status, "finalize")
        report = report_blocked(context.case, status, context.backend_name, sentinel)
        append_trace(context.trace_path, "report", {"report": report})
        return finalize_artifacts(context, status=status, report=report, blocked_terms=sentinel.blocked_terms)

    def finalize_backend_unavailable(self, context: RunContext, reason: str) -> CoScientistRunResult:
        context.add_capability_status(self.name, "llama_cpp_unavailable", "finalize")
        append_trace(context.trace_path, "backend_error", {"backend": context.backend_name, "reason": reason})
        report = report_backend_unavailable(context.case, context.backend_name, reason)
        append_trace(context.trace_path, "report", {"report": report})
        return finalize_artifacts(context, status="llama_cpp_unavailable", report=report)

    def run_and_finalize(
        self,
        context: RunContext,
        hypothesis: AgentMessage,
        critique: AgentMessage,
        sentinel: SentinelResult,
    ) -> CoScientistRunResult:
        spec = build_toy_experiment(hypothesis, critique)
        append_trace(context.trace_path, "toy_experiment_spec", spec)

        result = run_toy_experiment(spec, context.run_dir)
        context.add_artifact("toy_result", result.artifact_path)
        append_trace(
            context.trace_path,
            "toy_result",
            {
                "trace_id": result.trace_id,
                "name": result.name,
                "status": result.status,
                "artifact_ref": Path(result.artifact_path).name,
                "observations": result.observations,
            },
        )

        context.add_capability_status(self.name, "completed", "run")
        report = report_completed(context.case, context.backend_name, sentinel, result)
        append_trace(context.trace_path, "report", {"report": report})
        return finalize_artifacts(context, status="completed", report=report)


def _expect_type(value: object, expected_type: type, name: str):
    if not isinstance(value, expected_type):
        raise TypeError(f"Expected {name} to be {expected_type.__name__}")
    return value
