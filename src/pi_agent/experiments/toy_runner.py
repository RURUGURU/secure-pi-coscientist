from __future__ import annotations

from pathlib import Path

from pi_agent.schemas.messages import ToyExperimentResult, ToyExperimentSpec


def run_toy_experiment(spec: ToyExperimentSpec, output_dir: str | Path) -> ToyExperimentResult:
    """Run a deterministic toy experiment that proves harness execution."""

    output_path = Path(output_dir)
    output_path.mkdir(parents=True, exist_ok=True)
    artifact = output_path / "toy_result.txt"
    artifact.write_text(
        "\n".join(
            [
                f"name={spec.name}",
                "status=completed",
                "observation=co_scientist_loop_executed",
                "observation=no_patient_data_used",
            ]
        )
        + "\n",
        encoding="utf-8",
    )

    return ToyExperimentResult(
        trace_id=spec.trace_id,
        name=spec.name,
        status="completed",
        artifact_path=str(artifact),
        observations=["co_scientist_loop_executed", "no_patient_data_used"],
    )
