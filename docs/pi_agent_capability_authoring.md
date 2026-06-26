# PI Agent Capability Authoring Guide

This guide explains how to add a new PI Agent capability without weakening the
PC1/PC2 privacy boundary.

## What A Capability Is

A capability is one safe unit of work that PI Agent can call from a goal,
worker command, or local co-scientist loop. Examples:

- run dataset preflight,
- summarize aggregate metrics,
- check split leakage,
- call local `llama.cpp` with released public evidence,
- assemble a public report.

Capabilities are not throwaway plugins. They are the standard way to make PI
Agent useful across sites while keeping the public contract stable.

The Python package path is `src/pi_agent/addons/`. User-facing docs, API fields,
and UI labels should use capability terminology.

## Execution Contract

At the code level, a capability is a small callable unit:

```python
class PICapability(Protocol):
    name: str

    def run(self, context: RunContext, payload: dict[str, Any]) -> CapabilityResult:
        ...
```

The PC1/PC2 system adds a worker command registry and public-release gate:

```text
PI Agent goal or orchestrator
  -> CommandSpec
  -> PI Agent capability / PC2 worker function
  -> PrivateWorkerResult
  -> Sentinel + public-release validator
  -> PublicCard / PublicEventEnvelope / PublicReportCard
  -> PC1
```

The capability may read private data only on PC2. It must never serialize raw
rows, private file paths, patient-like identifiers, private artifacts, or tokens
to PC1.

## Capability Classification

Classify every capability before implementing it.

| Capability | Uses LLM | Reads private data | Requires approval | Public output |
| --- | --- | --- | --- | --- |
| Data inventory | No | Yes | No | `DataAnalysisCard` |
| Data quality | No | Yes | No | `DataAnalysisCard` |
| Split leakage | No | Yes | No | `DataAnalysisCard` |
| Dataset preflight | No | Yes | No | `DataAnalysisCard` |
| Metric analysis | No | Yes | No | `DataAnalysisCard` |
| Error analysis | No | Yes | No | `DataAnalysisCard` |
| Subgroup metric analysis | No | Yes | No | `DataAnalysisCard` |
| Hypothesis proposal | Yes | Public evidence only | No | `PublicEventEnvelope` |
| Plan review | Yes | Public evidence only | No | `PublicEventEnvelope` |
| Experiment runner | No | Yes | Yes | public step result |
| Report finalizer | No | Public cards only | No | `PublicReportCard` |

If a capability writes files, launches experiments, trains a model, edits code,
or touches a dataset in a state-changing way, set `requires_approval=True`.

## Required CommandSpec

Every PC2 worker capability must be registered with a `CommandSpec`.

```python
CommandSpec(
    name="analyze_data",
    uses_llm=False,
    reads_private_data=True,
    requires_approval=False,
    public_output_type="DataAnalysisCard",
    description="Run local dataset preflight checks without releasing rows or paths.",
)
```

Rules:

- `uses_llm=True` commands return `waiting_for_llm` when `llama.cpp` is unavailable.
- `reads_private_data=True` commands run only on PC2.
- `requires_approval=True` commands must consume an approved `StepProposal`.
- `public_output_type` must map to a validator-supported public schema.

## Public Output Rules

Public output must not contain:

- patient IDs or MRN/accession-like identifiers,
- absolute paths or raw filenames,
- row-level records,
- private artifact IDs,
- unreviewed free-form LLM text,
- unsuppressed small cells,
- URL/token-like text,
- references that can reconstruct suppressed groups by subtraction.

Artifact references must be opaque public IDs only.

## LLM Evidence Rule

LLM-backed capabilities must not reason from raw private data or empty context.
They require a public evidence bundle:

```json
{
  "protocol": "pi_agent_public_harness.v1",
  "sender_role": "pc1_pi_orchestrator",
  "receiver_role": "pc2_secure_worker_llm",
  "exchange_type": "released_public_evidence_refs",
  "refs": [
    {
      "id": "dataset-preflight",
      "type": "DataAnalysisCard",
      "summary": "Dataset preflight passed aggregate checks."
    }
  ]
}
```

If the bundle is missing or empty, return `insufficient_evidence`. Do not ask
the LLM to guess.

## Minimal Template

Runnable example:

```bash
PYTHONPATH=src python3 examples/capabilities/example_public_summary_capability.py
```

The example file returns a validator-backed `DataAnalysisCard` and is intentionally
not registered as a worker command. Use it as the smallest safe output shape
before wiring a capability into PC2.

```python
from __future__ import annotations

from pi_agent.addons.base import CapabilityResult
from pi_agent.harness.context import RunContext


class ExampleAnalysisCapability:
    name = "example_analysis"

    def run(self, context: RunContext, payload: dict[str, object]) -> CapabilityResult:
        value = str(payload.get("value", ""))
        if not value:
            return CapabilityResult(status="failed", payload={"reason": "missing_value"})

        return CapabilityResult(
            status="ok",
            payload={
                "summary": "Aggregate result only",
                "metrics": {"n": 10},
            },
        )
```

For PC1/PC2 worker capabilities, wrap the result through the public-release
validator before returning it through HTTP.

## Wiring Checklist

To expose a new capability through the Web UI and PC2 worker, make these changes
in this order:

1. Add the capability implementation under `src/pi_agent/addons/`.
2. Add a `CommandSpec` in `src/pi_agent/worker/commands.py`.
3. Resolve private IDs to PC2-local paths in `_resolve_private_payload()` if the
   capability reads private data.
4. Dispatch the command in `_run_data_command()` or `_run_llm_command()`.
5. Add the guided UI step in `frontend/src/lib/eventModel.js` only if it belongs
   in the default user flow.
6. Add tests for the addon, worker command, public release contract, and any UI
   guided-flow label.

Do not add a Web UI button that sends `manifest_path`, `metrics_path`, raw row
data, patient IDs, or tokens. PC1 sends public IDs; PC2 resolves them locally.

## Implemented Small Example: `analyze_subgroup_metrics`

The smallest concrete pattern is the current subgroup metric capability.

Files touched:

```text
src/pi_agent/addons/subgroup_metrics.py
src/pi_agent/worker/commands.py
src/pi_agent/worker/server.py
frontend/src/lib/eventModel.js
tests/test_data_analysis_addons.py
tests/test_secure_worker.py
```

Input from PC1:

```json
{"metrics_id": "baseline-metrics"}
```

Private resolution on PC2:

```text
metrics_id -> PI_METRICS_FILES registry -> private metrics JSON path
```

Public output:

```text
DataAnalysisCard(subgroup_metric_analysis)
```

Important safety behavior:

- PC1 never sends `metrics_path`.
- subgroup rows are aggregate only.
- `n < 5` subgroup cells are suppressed before release.
- report finalization receives only the released public card.

## Required Tests

Every new capability needs tests for:

1. happy path returns the expected public schema,
2. missing required input fails clearly,
3. private-data readers release no path, patient ID, raw filename, or row,
4. LLM commands without evidence return `insufficient_evidence`,
5. unavailable `llama.cpp` returns `waiting_for_llm`,
6. state-changing commands reject unapproved execution,
7. `n < 5` cells are suppressed or merged,
8. artifact refs are opaque public IDs.

## Review Checklist

Before merging a capability:

- Confirm its `CommandSpec`.
- Confirm deterministic behavior when no LLM is needed.
- Confirm no commercial LLM fallback.
- Confirm public-release validation runs after capability output.
- Confirm private artifacts remain under PC2-only storage.
- Confirm audit events are public-safe.
- Run the full test suite:

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```
