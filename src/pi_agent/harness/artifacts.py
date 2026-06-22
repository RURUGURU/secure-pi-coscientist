from __future__ import annotations

from pathlib import Path

from pi_agent.agents.reporter import write_report_html, write_summary_json
from pi_agent.harness.context import RunContext
from pi_agent.harness.trace import read_trace
from pi_agent.schemas.messages import CoScientistRunResult


def public_artifact_paths(context: RunContext) -> dict[str, str]:
    """Return trace-id scoped artifact references safe for remote API display."""

    public_paths: dict[str, str] = {}
    for name, path in context.artifact_paths.items():
        public_paths[name] = f"{context.trace_id}/{Path(path).name}"
    return public_paths


def finalize_artifacts(
    context: RunContext,
    *,
    status: str,
    report: str,
    blocked_terms: list[str] | None = None,
) -> CoScientistRunResult:
    """Write final report/summary artifacts and return the public run result."""

    events = read_trace(context.trace_path)
    context.status = status
    context.add_artifact("trace", context.trace_path)
    context.add_artifact(
        "report_html",
        write_report_html(context.run_dir, f"PI Agent Co-Scientist Run - {context.case}", report, events),
    )
    context.add_artifact("summary", context.run_dir / "summary.json")
    public_paths = public_artifact_paths(context)
    summary = {
        "trace_id": context.trace_id,
        "case": context.case,
        "status": status,
        "backend": context.backend_name,
        "blocked_terms": blocked_terms or [],
        "capabilities": context.capability_statuses,
        "addons": context.addon_statuses,
        "artifact_paths": context.artifact_paths,
        "artifact_paths_public": public_paths,
        "event_count": len(events),
    }
    write_summary_json(context.run_dir, summary)
    return CoScientistRunResult(
        trace_id=context.trace_id,
        case=context.case,
        status=status,  # type: ignore[arg-type]
        trace_path=str(context.trace_path),
        report=report,
        backend=context.backend_name,
        artifact_paths=dict(context.artifact_paths),
        artifact_paths_public=public_paths,
        events=events,
        blocked_terms=blocked_terms or [],
        capabilities=list(context.capability_statuses),
        addons=list(context.addon_statuses),
    )
