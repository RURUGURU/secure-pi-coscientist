# Secure PI Co-Scientist Architecture

This document describes the public architecture for Secure PI Co-Scientist.
PC1 and PC2 are runtime roles: PC1 coordinates the research goal and approval,
while PC2 owns private execution, local LLM calls, and public release checks.

## Design Goal

The system implements a secure co-scientist operating pattern:

- PC1 coordinates the research goal and human approval.
- PC2 holds private data, local analysis tools, local `llama.cpp`, and private
  artifacts.
- PC1 receives only validated public cards, public events, public reports, and
  opaque public artifact references.

The implementation favors deterministic contracts, explicit gates, and
reproducible contract checks over broad unbounded agent autonomy.

## System Diagram

```mermaid
flowchart TD
  Browser["PC1 Browser / CLI"] --> Web["PC1 Web API"]
  Web --> Store["GoalStore"]
  Store --> Approval["ProposalApproval"]
  Approval --> Client["RemoteWorkerClient"]
  Client -->|"direct numeric IP"| Worker["PC2 Secure Worker"]

  subgraph PrivatePC2["PC2 Private Boundary"]
    Worker --> Auth["Token Auth + PC1 Allowlist"]
    Auth --> Registry["Worker Command Registry"]
    Registry --> DataCapabilities["PI Agent Capabilities"]
    Registry --> LLMCommands["LLM Commands"]
    DataCapabilities --> Release["Public Release Validator"]
    LLMCommands --> LocalLLM["llama.cpp loopback"]
    LocalLLM --> Release
    Release --> PublicOutputs["Public Cards / Events / Reports"]
  end

  PublicOutputs --> Client
  Client --> Store
  Store --> Browser
```

## Runtime Boundaries

| Boundary | Allowed across boundary | Blocked across boundary |
| --- | --- | --- |
| PC1 -> PC2 worker | Safe command names, safe IDs, public evidence refs | Raw patient rows, PC2 file paths, worker URL credentials |
| PC2 worker -> local LLM | Public evidence bundle and local prompt | Non-loopback LLM egress by default |
| PC2 private -> public output | Aggregate cards, safe status, opaque public artifact IDs | Patient IDs, raw paths, raw filenames, small cells, tokens |
| Goal approval -> execution | Exact `step_id + proposal_hash` | Replay, wrong hash, expired proposal, unapproved step |

## Main Components

### PC1 Web UI and CLI

PC1 is the operator surface. It creates goals, displays public events, requests
human approval, and calls PC2 through `RemoteWorkerClient`.

PC1 does not read PC2 files. It does not construct private paths. It sends
registry IDs such as `synthetic-demo` or `baseline-metrics`.

### GoalStore

`GoalStore` persists:

- `goal.json`
- pending proposal metadata
- public event stream

It supports restart recovery, event cursor reads, blocked-state resume, and
completion gates.

### ProposalApproval

Each executable step has a stable proposal hash. Execution requires:

- matching `step_id`,
- matching `proposal_hash`,
- non-expired proposal,
- proposal not already consumed.

### RemoteWorkerClient

The PC1 client validates worker base URLs before sending tokens. It accepts only
loopback for local contract checks or private numeric IP ranges for PC1/PC2
direct-IP runs.

### PC2 Secure Worker

The worker owns private execution. It validates:

- token presence,
- token value,
- PC1 allowlist,
- safe command names,
- registered private files,
- public release safety.

The worker exposes:

```text
GET  /api/health
POST /api/worker/step
GET  /api/artifacts/<public_artifact_id>
```

### Command Registry

The registry declares each command's security properties:

- whether it uses LLM,
- whether it reads private data,
- whether human approval is required,
- expected public output type.

Unknown commands are rejected before dispatch.

### PI Agent Capabilities

The deterministic capability lane runs without LLM:

- inventory,
- required-field checks,
- patient/split leakage checks,
- aggregate metric analysis,
- aggregate error analysis,
- public report finalization.

### Local LLM Commands

LLM-backed commands call PC2-local `llama.cpp`:

- `propose_hypothesis`,
- `review_plan`,
- `evolve_plan`.

LLM commands require public evidence refs. If `llama.cpp` is unavailable, the
worker reports `waiting_for_llm` instead of using fallback text.

### Public Release Validator

Every public card/event/report is recursively scanned before release. The
validator rejects:

- patient-ID-like strings,
- MRN/accession-like strings,
- Unix and Windows absolute paths,
- URL/token-like public text,
- private artifact IDs,
- small unsuppressed counts,
- row-level tables,
- complement patterns that could reconstruct suppressed cells.

## Co-Scientist Loop

The local co-scientist loop is:

```text
PI objective
-> ideator hypothesis
-> Sentinel inspection
-> critic review
-> evolved hypothesis
-> Sentinel inspection
-> toy run
-> public report
```

The split-role goal loop is:

```text
goal question
-> analyze_data proposal
-> human approval
-> PC2 data preflight
-> public DataAnalysisCard
-> LLM proposal/review/evolve step
-> human approval
-> PC2 local LLM call
-> public LLM event
-> final public report
```

## Minimal Co-Scientist Analog Mapping

| External pattern | Minimal analog in this repo | Status |
| --- | --- | --- |
| Supervisor / PI | PC1 orchestrator and goal store | Implemented |
| Tool use | PC2 worker command registry | Implemented |
| Guardrails | Sentinel and public release validator | Implemented |
| Tracing | trace files and public event streams | Implemented |
| Human-in-the-loop | PC1 goal-mode proposal approval and review acknowledgements | Implemented |
| Reflection | `review_plan` and critic/review events | Implemented |
| Evolution | `evolve_plan` and revised plan events | Implemented |
| Meta-review | `finalize_report` deterministic report assembly | Limited |
| Ranking tournament | Multi-candidate Elo/tournament selection | Not implemented |
| Proximity search | Literature/embedding proximity search | Not implemented |
| Multi-agent debate | Pairwise debate across multiple candidates | Not implemented |

The design follows the same high-level separation used by agent frameworks:
orchestration, tools, guardrails, handoff boundaries, and traces are separate
units. This keeps the public harness contract debuggable in loopback contract
checks and in PC1/PC2 direct-IP runs.

Human approval is enforced by the PC1 goal-mode workflow before running an
approved step. The raw PC2 worker API is still protected by token and client
allowlist, but it is not a universal signed-approval enforcement layer for every
command. The local CLI harness is a single-machine presentation flow, not the
approval-gated production path.

LLM grounding is summary-level public grounding: LLM commands use released
public evidence references and summaries, not private rows or raw file paths.
Future richer grounding should add command-specific allowlisted fields and
metric spans before expanding the public evidence schema.

## Default Package Boundary

The default package contains synthetic examples and the secure harness. Site
integrations can attach fundus-image training jobs, institution-specific
registries, long-term storage, access policy, and stronger transport security
through PC2 capabilities and deployment configuration.

This repository does not claim SOTA or clinical performance by itself.

## Extension Points

Add new capability by adding:

1. a command spec in `src/pi_agent/worker/commands.py`,
2. a PC2 capability or worker implementation,
3. a public output contract,
4. release-validator tests,
5. goal/Web UI proposal handling if the command is operator-triggered,
6. runbook and acceptance-audit updates.

See `docs/pi_agent_capability_authoring.md` for the detailed capability contract.
