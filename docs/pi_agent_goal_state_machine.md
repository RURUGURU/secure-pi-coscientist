# PI Agent Goal State Machine

This document defines the persistent goal loop for the PC1/PC2 direct-IP PI Agent co-scientist.

The goal loop is not a one-shot experiment runner. It is a durable state machine that lets PC1 and PC2 communicate, pause, approve, resume, and recover.

## Goal Phases

| Phase | Meaning | Allowed next phases |
| --- | --- | --- |
| `created` | Goal exists but no work has started | `analyzing`, `blocked` |
| `analyzing` | PC2 runs deterministic data analysis | `proposing`, `blocked` |
| `proposing` | PI prepares one evidence-grounded step proposal | `waiting_approval`, `waiting_for_llm`, `blocked` |
| `waiting_for_llm` | LLM-backed approved step cannot proceed because local LLM is unavailable; the approval remains retryable | `running`, `blocked` |
| `waiting_approval` | One `StepProposal` is pending human approval | `running`, `blocked` |
| `running` | PC2 runs exactly one approved step | `reviewing`, `blocked` |
| `reviewing` | PI/critic reviews result and decides next step | `proposing`, `reporting`, `blocked` |
| `reporting` | PC2 finalizes public-safe report refs | `completed`, `blocked` |
| `completed` | Goal has a final public report | none |
| `blocked` | Goal cannot proceed without operator action | `analyzing`, `proposing`, `waiting_approval`, `running`, `reviewing`, `reporting` after explicit resume only |

## State Diagram

```mermaid
stateDiagram-v2
  [*] --> created
  created --> analyzing
  analyzing --> proposing
  proposing --> waiting_approval
  proposing --> waiting_for_llm
  waiting_for_llm --> running: retry_approved_step_after_llm_ready
  waiting_approval --> running: approve_proposal(step_id, proposal_hash)
  running --> reviewing
  reviewing --> proposing: next_step_needed
  reviewing --> reporting: enough_evidence
  reporting --> completed

  created --> blocked
  analyzing --> blocked
  proposing --> blocked
  waiting_approval --> blocked
  waiting_for_llm --> blocked
  running --> blocked
  reviewing --> blocked
  reporting --> blocked
  blocked --> analyzing: explicit_resume
  blocked --> proposing: explicit_resume
  blocked --> waiting_approval: explicit_resume
  blocked --> running: explicit_resume
  blocked --> reviewing: explicit_resume
  blocked --> reporting: explicit_resume
```

## Required GoalState Fields

```python
GoalState(
    goal_id="goal-abc123def456",
    title="Fundus secure co-scientist analysis",
    status="active",
    phase="analyzing",
    current_round=0,
    objective="Run secure analysis and propose one step",
    pending_step_id=None,
    approved_step_id=None,
    blocked_reason=None,
    last_public_seq=0,
    llm_status="unknown",
    last_public_event_id=None,
)
```

Rules:

- `status` is coarse and UI-facing.
- `phase` is the state-machine position.
- `last_public_seq` is visible to PC1.
- `last_private_seq` is storage-only and must not appear in public API responses.
- `pending_step_id` can point to only one proposal.
- `approved_step_id` can point to only one unconsumed approval.
- `blocked_reason` must be public-safe.
- A newly created goal cannot propose LLM or experiment steps before PC2 returns a public `DataAnalysisCard` from `analyze_data`.
- Goal proposals must use a registered worker `CommandSpec`; unknown capability/command names are rejected before creating `StepProposal` state.
- Lifecycle commands such as `run_approved_step` and `finalize_report` must use their dedicated endpoints, not generic `/messages` proposals.
- The current minimal implementation enforces the first-step rule at `GoalStore.propose_step`; future orchestrators must not bypass that store policy.
- A `blocked` goal cannot accept new `/messages` or create new `StepProposal` objects until `POST /api/goals/<goal_id>/resume` succeeds.
- A `blocked` goal cannot approve pending proposals or access approved steps until explicit resume succeeds.
- A `blocked` goal cannot use `finalize-report` to become `completed`; explicit resume must happen first, or a future separate blocked-report endpoint must make that status explicit.
- A `completed` goal cannot approve stale proposals or run stale approved steps.

## Public Event Order

A safe round emits these public event types:

```text
goal_created
step_proposed(analyze_data)
human_approval_required
proposal_approved
step_started
step_result_card(DataAnalysisCard)
step_proposed(next evidence-grounded step)
human_approval_required
proposal_approved
step_started
step_result_card
llm_public_event
llm_unavailable
insufficient_evidence
worker_step_blocked
goal_resumed
metric_analysis_card
critic_feedback
goal_updated
```

The runner must not emit `step_started` before `proposal_approved`.

## Approval Sequence

```mermaid
sequenceDiagram
  participant PC1 as "PC1 operator"
  participant PI as "PI orchestrator"
  participant PC2 as "PC2 secure worker"
  participant RV as "Release validator"

  PC1->>PI: create goal
  PI->>PC2: analyze_data
  PC2->>RV: private result
  RV-->>PI: public DataAnalysisCard
  PI->>PC2: propose_hypothesis(evidence_bundle)
  PC2->>RV: StepProposal
  RV-->>PI: public step_proposed
  PI-->>PC1: human_approval_required
  PC1->>PI: approve_proposal(step_id, proposal_hash)
  PI->>PC2: run_approved_step(step_id, proposal_hash)
  PC2->>RV: private step result
  RV-->>PI: public StepResultCard
  PI-->>PC1: goal_updated
```

## Failure Transitions

| Failure | Phase when detected | Public status | Required event |
| --- | --- | --- | --- |
| llama.cpp unavailable for LLM step | `running` | `waiting_for_llm`, approval remains retryable | `llm_unavailable`, no new `step_started` |
| llama.cpp unavailable for deterministic analysis | any | no failure | deterministic command continues |
| approved LLM step lacks sufficient released evidence | `running` | `blocked` | `insufficient_evidence` |
| latest data preflight needs review and has no acknowledgement | `proposing` or `reviewing` | no phase change | `data_preflight_review_required` response only |
| data review acknowledgement reason contains sensitive text | `reviewing` | no phase change | `public_payload_rejected` response only |
| worker unreachable | any PC1 remote call | `blocked` | `worker_unavailable` |
| worker unreachable before any approved-step response | `running` | `blocked`, approval remains retryable | `worker_unavailable`, no `step_started` |
| worker returns top-level failed status before any public card | `running` | `blocked`, approval remains retryable | `worker_step_failed`, no `step_started` |
| missing token | any non-health API | no goal mutation | `unauthorized` response only |
| non-allowlisted client | any non-health API | no goal mutation | `client_not_allowed` response only |
| split leakage or blocked worker data card | `analyzing` or `running` | `blocked` | `worker_step_blocked` |
| worker step or public card returns failed status | `running` | `blocked` | `worker_step_failed` |
| proposal hash mismatch | `waiting_approval` | no phase change | `proposal_hash_mismatch` |
| consumed proposal replay | `waiting_approval` or `running` | no phase change | `proposal_already_consumed` |
| unknown capability/worker command | any proposal request | no phase change | `unknown_worker_command` response only |
| lifecycle command submitted as generic proposal | any proposal request | no phase change | `command_not_proposable` response only |
| release validation failure | any PC2 outbound response | `blocked` or command failure | `release_validation_failed` |
| new message while blocked | `blocked` | no phase change | `goal_blocked` response only |
| approve proposal or run approved step while blocked | `blocked` | no phase change | `goal_blocked` response only |
| finalize report while blocked | `blocked` | no phase change | `goal_blocked` response only |
| finalize report before `reviewing` | `created`, `waiting_approval`, `running`, or `waiting_for_llm` | no phase change | `goal_not_ready_for_report` response only |
| finalize report with unacknowledged `needs_review`, `blocked`, or `failed` evidence card | `reviewing` | no phase change | `report_evidence_not_ready` response only |
| finalize report with mixed non-empty `analysis_scope` values | `reviewing` | no phase change | `report_scope_mismatch` response only, no worker call |
| new message or data-review acknowledgement after completion | `completed` | no phase change | `goal_completed` response only |
| approve proposal or run approved step after completion | `completed` | no phase change | `goal_completed` response only |
| final report worker cites source cards not sent by PC1 | `reporting` | `blocked` | `worker_protocol_error`, no `final_report_ready` |
| final report section or chart cites a card not sent by PC1 through `card_id` or `source_card_id` | `reporting` | `blocked` | `worker_protocol_error`, no `final_report_ready` |
| final report worker returns non-ok status | `reporting` | `blocked` | `final_report_failed` |

## Cursor And Replay Rules

PC1 reads public events with:

```text
GET /api/goals/<goal_id>/events?cursor=<last_seen_seq>
```

Rules:

- Cursor is a public sequence number, not a file offset.
- Public sequence numbers are monotonic per goal.
- Replaying from the same cursor is idempotent.
- The browser UI stores the last seen sequence and requests only events after that cursor during continuous goal monitoring.
- Private events are never returned from this endpoint.
- Restarting the process must not duplicate `step_started` or re-run an approved step.

## Resume Rules

Only blocked goals can be resumed.

Resume request must include:

```json
{
  "target_phase": "waiting_approval",
  "reason": "operator fixed local llama.cpp"
}
```

Current HTTP endpoint:

```text
POST /api/goals/<goal_id>/resume
```

Rules:

- `reason` must be public-safe.
- Resume cannot bypass approval.
- `target_phase="running"` requires an existing unconsumed `approved_step_id`.
- `target_phase="waiting_approval"` requires an existing `pending_step_id`.
- Resume cannot consume an expired proposal.
- Resume cannot change `normalized_args_hash`.
- Successful resume emits `goal_resumed`.
- Unsafe resume reasons are rejected before goal mutation.

## Minimum Tests

The state machine implementation is considered release-ready only when these
tests pass:

- Creating a goal starts in `created`.
- A plain natural-language `/messages` request without command fields creates the first `analyze_data` proposal for the configured synthetic dataset and still requires human approval.
- Unknown worker/capability commands are rejected before `step_proposed`, `human_approval_required`, or `pending_step_id` are written.
- Lifecycle commands such as `run_approved_step` and `finalize_report` are rejected from generic `/messages` proposals before state mutation.
- First proposed step must be `analyze_data`; `propose_hypothesis` before data preflight returns `data_preflight_required`.
- Deterministic analysis releases a public `DataAnalysisCard` before LLM or experiment proposals.
- The latest released `dataset_preflight` card controls LLM proposal eligibility; an older ok card cannot override a newer blocked or failed card.
- A latest `dataset_preflight` with `status=needs_review` blocks LLM proposals until `data_preflight_review_acknowledged` references that exact preflight event.
- LLM-backed proposals rebuild a `pi_agent_public_harness.v1` evidence bundle
  from released public events, including immutable `source_event_id`
  provenance for data-analysis cards; caller-authored evidence text in
  `command_args` is ignored.
- Deterministic follow-up analysis proposals inherit the latest public dataset-preflight `analysis_scope` unless the operator explicitly supplies a public-safe scope.
- Data review acknowledgement rejects private paths, patient IDs, and image filenames without writing the acknowledgement event.
- Missing LLM moves the approved LLM step into `waiting_for_llm` without consuming approval or writing a new `step_started`.
- Insufficient released evidence for an approved LLM step moves `running -> blocked`, not `reviewing`.
- Successful released LLM text is recorded as `llm_public_event` with the public evidence provenance used for that LLM step, so agent communication is visible to PC1 without losing its analysis source.
- Final report assembly includes released `llm_public_event` sections as well as public data-analysis cards only when the LLM event's recorded data-analysis evidence still resolves to the latest included card revision.
- Valid proposal moves `proposing -> waiting_approval`.
- Approval with correct hash moves `waiting_approval -> running`.
- Runner completion moves `running -> reviewing`.
- Worker step or released public card `failed` status moves `running -> blocked`, not `reviewing`.
- Enough evidence moves `reviewing -> reporting -> completed`.
- Unacknowledged `needs_review`, `blocked`, or `failed` public evidence cards reject `finalize-report` with `report_evidence_not_ready` before the worker finalizer is called.
- A `needs_review` dataset-preflight card can be finalized only when a public `data_preflight_review_acknowledged` event references the exact preflight event id.
- Acknowledgements for superseded data-preflight cards are omitted from the default final report input; final reports use the latest public card per `card_id`.
- LLM public events grounded only in superseded data-analysis cards are omitted from the default final report input; final reports use current evidence provenance rather than reusable `card_id` alone.
- Final report assembly rejects mixed non-empty `analysis_scope` values before the worker finalizer is called, so preflight, metric, and error-analysis cards from different dataset/run scopes are not silently combined.
- Final report worker responses must cite exactly the current public `DataAnalysisCard.card_id` set that PC1 sent for finalization; unreleased, stale, missing, duplicate `source_card_ids`, or nested section/chart `card_id`/`source_card_id` references outside that set block completion as `worker_protocol_error`.
- Worker unreachable moves current phase to `blocked`.
- Worker connection failure before any response preserves `approved_step_id`, emits no `step_started`, and allows retry after explicit resume.
- Blocked goal rejects new proposal/message attempts with `goal_blocked` until explicit resume.
- Blocked goal rejects pending approval and approved-step access with `goal_blocked` until explicit resume.
- Blocked goal rejects `finalize-report` with `goal_blocked` and must not emit `final_report_ready`.
- Non-reviewing goals reject `finalize-report` with `goal_not_ready_for_report` and must not emit `final_report_ready`.
- Failed final report generation moves to `blocked` and must not emit `final_report_ready` or `completed`.
- Completed goals reject late proposals and data-review acknowledgements with `goal_completed`.
- Completed goals reject stale approval and approved-step access with `goal_completed`.
- Resume from `blocked -> running` preserves the approved step and allows retry.
- Resume with a private path or patient identifier in `reason` is rejected.
- Restart preserves pending proposal and cursor replay.
