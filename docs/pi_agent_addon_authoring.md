# PI Agent Addon Authoring Guide

This guide defines how to add a new PI Agent addon without weakening the PC1/PC2 security boundary.

## What Addon Means Here

In this repository, an addon is the standard unit for attaching a new capability
to PI Agent. It is not a temporary mock module. A new analysis, local LLM step,
reporting step, or worker-side function should be exposed as an addon and then
registered through the harness.

The minimal addon contract is:

```python
class PIAddon(Protocol):
    name: str

    def run(self, context: RunContext, payload: dict[str, Any]) -> AddonResult:
        ...
```

The PC1/PC2 architecture keeps that idea and adds a worker command registry and
public-release gate:

```text
PI orchestrator
  -> CommandSpec
  -> PI Agent addon / private worker function
  -> PrivateWorkerResult
  -> public-release validator
  -> PublicCard / PublicEventEnvelope / PublicReportCard
  -> PC1
```

An addon may read private data only on PC2. It must not return private data
directly to PC1. The outward-facing contract is always public card/event/report
data.

## Addon Classification

Before writing an addon, classify it.

| Addon type | Uses LLM | Reads private data | Requires approval | Public output |
| --- | --- | --- | --- | --- |
| Data inventory | No | Yes | No | `DataAnalysisCard` |
| Data quality | No | Yes | No | `DataAnalysisCard` |
| Split leakage | No | Yes | No | `DataAnalysisCard` |
| Dataset preflight | No | Yes | No | `DataAnalysisCard` |
| Metric analysis | No | Yes | No | `DataAnalysisCard` |
| Error analysis | No | Yes | No | `DataAnalysisCard` |
| Hypothesis proposal | Yes | No direct raw data | No | `StepProposal` |
| Plan review | Yes | No direct raw data | No | `ReviewCard` |
| Experiment runner | No | Yes | Yes | `StepResultCard` |
| Report finalizer | No | Public cards only | No | `PublicReportCard` |
| Public artifact serving | No | Public artifact registry only | No | `PublicArtifact` JSON |

If an addon writes files, launches experiments, trains a model, edits code, or touches a dataset, set `requires_approval=True`.

## Required CommandSpec

Every worker addon must be registered with a `CommandSpec`.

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

- `uses_llm=True` commands must handle `llama.cpp` unavailable as `waiting_for_llm`.
- `reads_private_data=True` commands may run only on PC2.
- `requires_approval=True` commands must consume an approved `StepProposal`.
- `public_output_type` must map to a validator-supported public schema.

## Private Result Rule

Addon internals may create a private result:

```python
PrivateWorkerResult(
    command="analyze_data",
    status="ok",
    private_payload={"manifest_path": "/data/fundus/private.csv"},
    private_artifact_ids=["private-artifact-123"],
)
```

That object must never be serialized to PC1.

The only allowed outbound path is:

```python
public = release_validator.to_public_card(private_result)
```

## Public Output Rules

Public output must satisfy all rules:

- No patient IDs.
- No MRN/accession-like identifiers.
- No absolute paths.
- No raw filenames.
- No row-level records.
- No private artifact IDs.
- No unreviewed free-form LLM text.
- Small cells are suppressed or merged.
- Suppressed groups cannot be reconstructed by subtraction.
- Artifact refs are opaque public IDs only.
- Public artifact endpoints must accept only opaque IDs, never filenames or paths.

## Evidence Bundle Rule

LLM-backed addons must not reason from raw private data or empty context.

Required input shape:

```python
{
    "goal_id": "goal-abc123def456",
    "evidence_bundle": {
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
}
```

If the bundle is missing or empty, return:

```json
{"status": "insufficient_evidence"}
```

Do not ask the LLM to guess. PC1 must rebuild this bundle from already released
public events; caller-authored private result refs or raw paths are not valid
LLM context.

## Approval Rule

An addon that can change state must run only after exact proposal approval.

Required proposal fields:

```text
step_id
command
normalized_args_hash
proposal_hash
evidence_refs
expected_side_effects
estimated_runtime_seconds
expires_at
idempotency_key
```

`run_approved_step` must verify:

- `step_id` matches the pending proposal.
- `proposal_hash` matches the pending proposal.
- approval is not expired.
- proposal was not consumed before.
- idempotency key was not used before.

## Minimal Addon Template

```python
from __future__ import annotations

from pi_agent.addons.base import AddonResult
from pi_agent.harness.context import RunContext


class ExampleAnalysisAddon:
    name = "example_analysis"

    def run(self, context: RunContext, payload: dict[str, object]) -> AddonResult:
        value = str(payload.get("value", ""))
        if not value:
            return AddonResult(status="failed", payload={"reason": "missing_value"})

        return AddonResult(
            status="ok",
            payload={
                "summary": "Aggregate result only",
                "metrics": {"n": 10},
            },
        )
```

For PC1/PC2 worker addons, wrap the result through the public-release validator before returning it through HTTP.

The default dataset addon is `DatasetPreflightAddon`, which combines inventory, required-field quality checks, and split-leakage checks. Keep narrow commands such as `check_split_leakage` available for focused review, but use preflight as the first `analyze_data` step in a goal loop.

## Required Tests For A New Addon

Every new addon needs these tests:

1. Happy path returns the expected public schema.
2. Missing required input fails clearly.
3. If it reads private data, public output contains no path, patient ID, raw filename, or row-level record.
4. If it uses LLM, missing evidence returns `insufficient_evidence`.
5. If it uses LLM, unavailable llama.cpp returns `waiting_for_llm`.
6. If it can mutate state, unapproved execution returns `approval_required`.
7. If it emits groups, `n < 5` is suppressed or merged.
8. If it emits artifacts, refs are opaque public IDs.

## Review Checklist

Before merging an addon:

- Confirm its `CommandSpec`.
- Confirm deterministic behavior when no LLM is needed.
- Confirm no commercial LLM fallback.
- Confirm public-release validation runs after addon output.
- Confirm private artifacts remain under PC2-only storage.
- Confirm audit events are public-safe.
- Run the full test suite:

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```
