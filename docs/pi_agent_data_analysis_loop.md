# PI Agent Data Analysis Loop

This document defines the data-analysis lane for the direct-IP PC1/PC2 PI Agent co-scientist system.

The system is not a one-shot experiment launcher. PC1 and PC2 should keep a durable goal open, exchange public cards, and advance only one reviewed step at a time.

## Roles

| Node | Responsibility | Must not do |
| --- | --- | --- |
| PC1 PI/Web UI | Own the goal, proposal, approval, public event stream, and final public report request | Read PC2 manifest paths, raw image paths, patient IDs, or private artifacts |
| PC2 Worker | Resolve local `manifest_id` / `metrics_id`, run deterministic analysis, call local LLM, validate public outputs | Return row-level records, patient IDs, local paths, tokens, or unsuppressed small cells |

## Required First Step

Every research goal starts with `analyze_data`.

```text
PC1 create goal
-> propose analyze_data {"manifest_id": "retinamnist-public"}
-> human approve
-> PC2 dataset-preflight capability
-> PC2 release validator
-> PC1 records DataAnalysisCard
```

`analyze_data` combines:

- `DataInventoryAddon`: aggregate row, split, and label counts.
- `DataQualityAddon`: missing required-field counts.
- `SplitLeakageAddon`: patient-overlap and duplicate-hash split leakage checks.

The class names retain the historical `Addon` suffix, but the public concept is
PI Agent capability.

The returned `DataAnalysisCard` is the evidence boundary for the rest of the loop.

## Analysis Commands

| Command | PC2 input from PC1 | PC2 private resolution | Public output |
| --- | --- | --- | --- |
| `analyze_data` | `{"manifest_id": "retinamnist-public"}` | registered local manifest path | `DataAnalysisCard(dataset_preflight)` |
| `check_split_leakage` | `{"manifest_id": "retinamnist-public"}` | registered local manifest path | `DataAnalysisCard(split_leakage)` |
| `analyze_class_balance` | `{"manifest_id": "retinamnist-public"}` | registered local manifest path | `DataAnalysisCard(class_balance)` |
| `analyze_metrics` | `{"metrics_id": "baseline-metrics"}` | registered local metrics JSON | `DataAnalysisCard(metric_analysis)` |
| `analyze_errors` | aggregate counts only | none or PC2-owned aggregate payload | `DataAnalysisCard(error_analysis)` |
| `analyze_subgroup_metrics` | `{"metrics_id": "baseline-metrics"}` | registered local aggregate subgroup metrics JSON | `DataAnalysisCard(subgroup_metric_analysis)` |
| `draft_model_card` | `{"manifest_id": "retinamnist-public", "metrics_id": "baseline-metrics"}` | registered local manifest and metrics paths | `DataAnalysisCard(model_card_summary)` |
| `finalize_report` | validated public cards/events | no private data read | `PublicReportCard` |

PC1 must not send `manifest_path` or `metrics_path`. The worker rejects those fields before dispatch.

## Goal Loop

```text
created
-> waiting_approval(analyze_data)
-> running
-> reviewing(DataAnalysisCard)
-> waiting_approval(next analysis or LLM step)
-> running
-> reviewing(new public card/event)
-> reporting
-> completed
```

Recommended minimal sequence:

```text
1. analyze_data
2. analyze_class_balance
3. analyze_metrics
4. analyze_errors
5. analyze_subgroup_metrics
6. draft_model_card
7. propose_hypothesis or review_plan with released evidence refs
8. finalize_report
```

Each step is proposed, approved, run, and recorded separately. Do not batch several experiments into one command.

## Public Safety Rules

- Public cards contain aggregate metrics, coarse status, caveats, and public-safe chart tables only.
- Counts below the public threshold are represented as `suppressed`.
- A table without an aggregate `n` column is rejected.
- A final report is rejected if multiple cards can reconstruct a suppressed small cell by subtraction.
- LLM prompts receive a canonical `pi_agent_public_harness.v1` evidence bundle
  rebuilt from released public events; caller-authored evidence text is ignored.
- `llama.cpp` unavailability pauses LLM-backed steps as `waiting_for_llm`; deterministic data analysis still runs.

## Current Evidence

The current test suite covers deterministic analysis, goal gating, release validation, worker command dispatch, web goal flow, and public report finalization:

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

Current measured result is recorded in `docs/pi_agent_acceptance_audit.md`.

Real split-PC readiness still requires same-network direct-IP evidence:

```bash
PYTHONPATH=src python3 scripts/check_pc2_readiness.py ...
PYTHONPATH=src python3 scripts/check_direct_ip.py --worker-url http://<pc2-private-ip>:9000 --run-check --check-llm ...
PYTHONPATH=src python3 scripts/pi_agent_go_no_go.py --pc2-readiness <pc2.json> --direct-ip <direct.json>
```

Loopback tests prove implementation behavior only. They do not prove a real PC1/PC2 installation is ready.
