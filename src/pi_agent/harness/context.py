from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from uuid import uuid4


@dataclass
class RunContext:
    """Shared state for one co-scientist run."""

    trace_id: str
    case: str
    backend_name: str
    run_dir: Path
    trace_path: Path
    status: str = "running"
    artifact_paths: dict[str, str] = field(default_factory=dict)
    capability_statuses: list[dict[str, str]] = field(default_factory=list)

    def add_artifact(self, name: str, path: str | Path) -> None:
        self.artifact_paths[name] = str(path)

    @property
    def addon_statuses(self) -> list[dict[str, str]]:
        """Compatibility alias for clients that still read addon status rows."""

        return self.capability_statuses

    def add_capability_status(self, name: str, status: str, stage: str = "") -> None:
        entry = {"name": name, "status": status}
        if stage:
            entry["stage"] = stage
        self.capability_statuses.append(entry)

    def add_addon_status(self, name: str, status: str, stage: str = "") -> None:
        """Compatibility alias; new code should call add_capability_status."""

        self.add_capability_status(name, status, stage)


def create_run_context(
    case: str,
    backend_name: str,
    output_root: str | Path = "runs/coscientist_demo",
) -> RunContext:
    """Create stable paths and identifiers for one demo run."""

    trace_id = f"demo-{uuid4().hex[:12]}"
    run_dir = Path(output_root) / trace_id
    return RunContext(
        trace_id=trace_id,
        case=case,
        backend_name=backend_name,
        run_dir=run_dir,
        trace_path=run_dir / "trace.jsonl",
    )
