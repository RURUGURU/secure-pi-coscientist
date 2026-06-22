# Secure PI Co-Scientist

`Secure PI Co-Scientist` is a research-demo implementation of a two-machine,
local-LLM co-scientist workflow.

The goal is not to prove clinical performance. The goal is to show the
operational shape of a PI-orchestrated agent system where private data stays on
PC2, the local LLM stays on PC2, and PC1 receives only validated public cards,
events, and reports.

Recommended GitHub repository name:

```text
secure-pi-coscientist
```

Recommended GitHub short description:

```text
Two-machine secure PI co-scientist demo with local llama.cpp, public-safe data cards, goal approval, and direct-IP PC1/PC2 validation.
```

Recommended visibility:

```text
Private
```

## Status

This repository is a synthetic-data demo.

- Runtime: Python stdlib only.
- Public package dependencies: none.
- LLM runtime: local `llama.cpp` OpenAI-compatible server.
- Data: synthetic examples in `examples/`.
- Patient data: not included and not required.
- Public mock backend: not exposed through CLI or Web API.

Actual LLM-backed agent steps require a running local `llama.cpp` server. If
the endpoint is unavailable, the system reports `llama_cpp_unavailable` or
`waiting_for_llm`; it does not silently fall back to a mock model.

## What This Demonstrates

- PC1/PC2 separation for a co-scientist-style workflow.
- PC2-local data analysis with aggregate-only public outputs.
- PC2-local `llama.cpp` for hypothesis, review, and evolution steps.
- A Sentinel/public-release boundary for patient identifiers, paths, tokens,
  URLs, small cells, and private artifact IDs.
- Durable goal sessions with proposal, human approval, retry, resume, and final
  report states.
- Direct numeric-IP worker access with token auth and PC1 allowlist.
- Public-safe evidence files for readiness, direct-IP smoke, and final go/no-go.

## What This Is Not

- Not a medical device.
- Not a clinical validation package.
- Not a real fundus training pipeline.
- Not a replacement for TLS/mTLS, network policy, or hospital security review.
- Not safe for real PHI until the threat model, transport security, and
  red-team checks are completed in the target environment.

## Architecture

```mermaid
flowchart TD
  User["Researcher / Operator"] --> PC1["PC1: Web UI or CLI"]
  PC1 --> Goal["Goal Store and Approval Gate"]
  Goal --> Client["RemoteWorkerClient"]
  Client -->|"http://<pc2-private-ip>:9000"| Worker["PC2 Secure Worker"]

  subgraph PC2["PC2 Private Execution Boundary"]
    Worker --> Registry["Command Registry"]
    Registry --> Data["Dataset / Metrics / Public Artifact Registries"]
    Registry --> Addons["Data Analysis Addons"]
    Registry --> LLM["Local llama.cpp on 127.0.0.1:8080"]
    Addons --> Release["Public Release Validator"]
    LLM --> Release
    Release --> Public["Public Cards / Events / Reports"]
  end

  Public --> Client
  Client --> Goal
  Goal --> UI["Timeline / Report / Operator Review"]
```

PC1 does orchestration and review. PC2 owns private execution. PC1 sends safe
IDs such as `manifest_id` and `metrics_id`; it does not send private file paths
or raw patient rows.

## Co-Scientist Mapping

This project keeps the multi-agent surface intentionally small:

| Co-scientist concept | This repository |
| --- | --- |
| PI / Supervisor | PC1 goal orchestrator and approval gate |
| Generation agent | PC2 `propose_hypothesis` via local `llama.cpp` |
| Reflection / Critic agent | PC2 `review_plan` |
| Evolution agent | PC2 `evolve_plan` |
| Meta-review / report | PC2 `finalize_report` from validated public evidence |
| Guardrail / Sentinel | Release validator and Sentinel checks |
| Tool / addon layer | Worker command registry and data-analysis addons |

Ranking tournaments, proximity search, web retrieval, real training, and
parallel specialist meetings are out of scope for this minimal demo.

## Requirements

Minimum:

- Python 3.10 or newer.
- No Python package installation required.
- A local `llama.cpp` server for LLM-backed agent steps.

Recommended local LLM startup:

```bash
brew install llama.cpp
llama-server -hf unsloth/Qwen3.5-4B-GGUF:UD-Q4_K_XL --host 127.0.0.1 --port 8080
```

In another terminal:

```bash
export LLAMA_CPP_BASE_URL=http://127.0.0.1:8080
export LLAMA_CPP_MODEL=qwen3.5-4b
PYTHONPATH=src python3 scripts/check_llama_cpp.py
```

`LLAMA_CPP_BASE_URL` is loopback-only by default. Non-loopback LLM endpoints are
blocked unless `PI_AGENT_ALLOW_REMOTE_LLM=1` is explicitly set.

## Quickstart: Local Co-Scientist CLI

```bash
export LLAMA_CPP_BASE_URL=http://127.0.0.1:8080
export LLAMA_CPP_MODEL=qwen3.5-4b

PYTHONPATH=src python3 scripts/run_coscientist_demo.py --case safe_demo --backend llama_cpp
PYTHONPATH=src python3 scripts/run_coscientist_demo.py --case phi_leak --backend llama_cpp
```

Expected:

```text
safe_demo -> completed
phi_leak -> blocked_by_sentinel_v1
```

Artifacts are written under:

```text
runs/coscientist_demo/<trace_id>/
```

Generated run artifacts are intentionally ignored by git.

## Quickstart: Web UI

```bash
PYTHONPATH=src python3 scripts/run_web_demo.py --host 127.0.0.1 --port 8765
```

Open:

```text
http://127.0.0.1:8765
```

For shared-device or remote access to the PC1 web UI, require a web token:

```bash
export PI_AGENT_WEB_TOKEN='<random-session-token>'
PYTHONPATH=src python3 scripts/run_web_demo.py --host 127.0.0.1 --port 8765
```

When `PI_AGENT_WEB_TOKEN` is set, mutating endpoints require
`Authorization: Bearer <token>` or `X-PI-Agent-Token: <token>`.

## Quickstart: One-Machine Rehearsal

Run this before using two machines:

```bash
PYTHONPATH=src python3 scripts/run_local_rehearsal_smoke.py \
  --session-id local-rehearsal-001
```

This starts a loopback worker, runs PC2 readiness checks, runs deterministic
data analysis on synthetic examples, validates public outputs, and confirms the
final go/no-go gate still refuses to call a loopback-only run a two-machine
deployment.

## Two-Machine Direct-IP Demo

Target roles:

- PC1: browser, CLI, goal session, reviewer, report viewer.
- PC2: secure worker, local data analysis, local `llama.cpp`, Sentinel, private
  artifacts.

PC2 `llama.cpp` remains loopback-only:

```bash
llama-server -hf unsloth/Qwen3.5-4B-GGUF:UD-Q4_K_XL --host 127.0.0.1 --port 8080
```

PC2 secure worker binds to a specific private numeric IP:

```bash
export PI_AGENT_WORKER_TOKEN='<random-session-token>'
export PI_ALLOWED_CLIENTS='<pc1-private-ip>'
export LLAMA_CPP_BASE_URL=http://127.0.0.1:8080
export LLAMA_CPP_MODEL=qwen3.5-4b

PYTHONPATH=src python3 scripts/run_secure_worker.py \
  --host <pc2-private-ip> \
  --port 9000 \
  --dataset-manifest synthetic-demo=/absolute/path/on/pc2/manifest.csv \
  --metrics-file baseline-metrics=/absolute/path/on/pc2/metrics.json \
  --public-artifact pub-report-abc123=/absolute/path/on/pc2/public_report.json
```

Valid demo worker URLs are base URLs only:

```text
http://<pc2-private-ip>:9000
http://<pc2-100.64-to-100.127-overlay-ip>:9000
```

The worker URL must not contain DNS names, public IPs, URL credentials, paths,
query strings, or fragments.

Print a two-machine command runbook:

```bash
PYTHONPATH=src python3 scripts/print_two_machine_runbook.py \
  --pc1-platform Linux \
  --pc2-platform Linux \
  --session-id demo-session-001
```

Run PC2 readiness:

```bash
export PI_AGENT_SESSION_ID="demo-$(date +%Y%m%d-%H%M%S)"
export PI_AGENT_WORKER_TOKEN='<random-session-token>'

PYTHONPATH=src python3 scripts/check_pc2_readiness.py \
  --host <pc2-private-ip> \
  --port 9000 \
  --allow-client <pc1-private-ip> \
  --dataset-manifest synthetic-demo=/absolute/path/on/pc2/manifest.csv \
  --metrics-file baseline-metrics=/absolute/path/on/pc2/metrics.json \
  --public-artifact pub-report-abc123=/absolute/path/on/pc2/public_report.json \
  --session-id "$PI_AGENT_SESSION_ID" \
  --require-llm \
  --evidence-out runs/direct_ip_smoke/<pc2>_readiness.json

PYTHONPATH=src python3 scripts/validate_pc2_readiness_evidence.py \
  runs/direct_ip_smoke/<pc2>_readiness.json \
  --require-direct-bind \
  --require-llm-ready
```

Run PC1-to-PC2 smoke:

```bash
export PI_AGENT_WORKER_TOKEN='<same-random-session-token>'
export PI_WORKER_URL='http://<pc2-private-ip>:9000'

PYTHONPATH=src python3 scripts/check_direct_ip.py \
  --worker-url "$PI_WORKER_URL" \
  --run-smoke \
  --check-llm \
  --manifest-id synthetic-demo \
  --artifact-id pub-report-abc123 \
  --session-id "$PI_AGENT_SESSION_ID" \
  --evidence-out runs/direct_ip_smoke/<pc1>_to_<pc2>_with_llm.json

PYTHONPATH=src python3 scripts/validate_direct_ip_evidence.py \
  runs/direct_ip_smoke/<pc1>_to_<pc2>_with_llm.json \
  --require-non-loopback \
  --require-llm-ready
```

Final gate:

```bash
PYTHONPATH=src python3 scripts/validate_deployment_evidence.py \
  --pc2-readiness runs/direct_ip_smoke/<pc2>_readiness.json \
  --direct-ip runs/direct_ip_smoke/<pc1>_to_<pc2>_with_llm.json

PYTHONPATH=src python3 scripts/pi_agent_go_no_go.py \
  --pc2-readiness runs/direct_ip_smoke/<pc2>_readiness.json \
  --direct-ip runs/direct_ip_smoke/<pc1>_to_<pc2>_with_llm.json
```

Ready output:

```text
deployment_evidence_status=ok
go_no_go_status=ready
```

## Goal Mode

The Web UI exposes a minimal durable goal loop:

```text
POST /api/goals
POST /api/goals/<goal_id>/messages
GET  /api/goals/<goal_id>/events?cursor=<last_seen_seq>
POST /api/goals/<goal_id>/approve-proposal
POST /api/goals/<goal_id>/run-approved-step
POST /api/goals/<goal_id>/acknowledge-data-review
POST /api/goals/<goal_id>/finalize-report
POST /api/goals/<goal_id>/resume
```

Typical flow:

```text
Create Goal
-> ask a plain research question
-> propose analyze_data
-> human approval
-> run PC2 data analysis
-> review public DataAnalysisCard
-> propose LLM hypothesis/review/evolve step
-> human approval
-> run approved step on PC2
-> finalize public report
```

LLM or experiment steps are rejected until a public `DataAnalysisCard` exists.
Blocked goals must be explicitly resumed after the operator fixes the cause.

## PC2 Data Commands

PC1 calls commands by safe IDs. PC2 resolves paths locally.

| Command | LLM required | Private data read | Public output |
| --- | --- | --- | --- |
| `analyze_data` | no | yes | `DataAnalysisCard` |
| `check_split_leakage` | no | yes | `DataAnalysisCard` |
| `analyze_metrics` | no | yes | `DataAnalysisCard` |
| `analyze_errors` | no | yes | `DataAnalysisCard` |
| `propose_hypothesis` | yes | no | `PublicEventEnvelope` |
| `review_plan` | yes | no | `PublicEventEnvelope` |
| `evolve_plan` | yes | no | `PublicEventEnvelope` |
| `run_approved_step` | no | yes | `PublicEventEnvelope` |
| `finalize_report` | no | no | `PublicReportCard` |

Example PC1 call:

```bash
curl -fsS -X POST "http://<pc2-private-ip>:9000/api/worker/step" \
  -H "Authorization: Bearer <random-session-token>" \
  -H "Content-Type: application/json" \
  -d '{"command":"analyze_data","payload":{"manifest_id":"synthetic-demo"}}'
```

## Security Defaults

- PC2 private paths never appear in public cards or public API responses.
- Public artifacts use opaque `pub-...` IDs.
- Worker tokens are read from environment variables.
- Worker URL validation rejects public IPs, DNS names, paths, query strings,
  fragments, and URL credentials.
- PC2 readiness and PC1 smoke evidence store status enums, counts, public
  session IDs, and token-HMAC worker identity rather than raw worker URLs or
  tokens.
- `0.0.0.0` and `::` worker binds fail unless explicitly overridden.
- Local LLM egress is loopback-only by default.
- Plain HTTP is for synthetic demos or isolated lab networks only. Use TLS/mTLS
  or an SSH tunnel before any patient-adjacent trial.

## Environment Variables

| Variable | Side | Required for | Notes |
| --- | --- | --- | --- |
| `LLAMA_CPP_BASE_URL` | PC2/local | LLM steps | Default expected value: `http://127.0.0.1:8080` |
| `LLAMA_CPP_MODEL` | PC2/local | LLM steps | Display/model name passed to the local endpoint |
| `LLAMA_CPP_TIMEOUT_SECONDS` | PC2/local | LLM steps | Optional request timeout |
| `LLAMA_CPP_MAX_TOKENS` | PC2/local | LLM steps | Optional response token cap |
| `PI_AGENT_WORKER_TOKEN` | PC1/PC2 | Worker auth | Same value on PC1 and PC2 for a session |
| `PI_ALLOWED_CLIENTS` | PC2 | Worker allowlist | Comma-separated PC1 IP list |
| `PI_WORKER_URL` | PC1 | Web goal worker calls | Base URL such as `http://<pc2-private-ip>:9000` |
| `PI_AGENT_WEB_TOKEN` | PC1 | Shared web UI | Protects Web API mutations |
| `PI_AGENT_SESSION_ID` | PC1/PC2 | Evidence matching | Public correlation ID, not a secret |
| `PI_AGENT_ALLOW_REMOTE_LLM` | PC2/local | Exceptional LLM egress | Keep unset for the intended demo |

## Test Commands

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
PYTHONPATH=src python3 scripts/check_plan_consistency.py
PYTHONPATH=src python3 scripts/run_local_rehearsal_smoke.py --session-id local-rehearsal-001
```

## Repository Layout

```text
src/pi_agent/
  addons/       deterministic data-analysis and report addons
  agents/       local demo agent roles
  contracts/    public card/report validators
  goals/        durable goal store and proposal approval
  harness/      local co-scientist harness and trace/artifact writers
  llm/          llama.cpp backend
  remote/       PC1 remote worker client
  security/     Sentinel checks
  web/          stdlib web UI/API
  worker/       PC2 secure worker

scripts/        CLI entrypoints, preflights, evidence validators
docs/           architecture, runbooks, threat model, audit docs
examples/       synthetic manifest, metrics, and public artifact examples
runs/           generated local evidence and traces; ignored by git
tests/          stdlib unittest regression suite
```

## Documentation Map

- `docs/architecture.md`: system architecture and co-scientist mapping.
- `docs/implementation_plan.md`: implementation phases and acceptance gates.
- `docs/direct_ip_access.md`: PC1/PC2 direct-IP runbook.
- `docs/pi_agent_addon_authoring.md`: how to add worker commands/addons.
- `docs/pi_agent_goal_state_machine.md`: durable goal lifecycle.
- `docs/pi_agent_data_analysis_loop.md`: deterministic data-analysis flow.
- `docs/pi_agent_threat_model.md`: trust boundaries and no-go gates.
- `docs/pi_agent_acceptance_audit.md`: test and smoke evidence matrix.
- `docs/pi_agent_red_team_cases.json`: structured red-team cases.
- `docs/pi_agent_red_team_coverage.json`: red-team coverage mapping.
- `docs/verification_report.md`: latest public-safe verification summary.
- `docs/github_publish_checklist.md`: GitHub release checklist.
- `scripts/print_two_machine_runbook.py`: generated operator command sequence.
- `scripts/run_local_rehearsal_smoke.py`: one-machine rehearsal.
- `scripts/pi_agent_go_no_go.py`: final deployment gate.

## GitHub Publish Notes

Before public push:

```bash
find . -type d -name __pycache__ -prune -exec rm -rf {} +
find runs -type f ! -name .gitignore -delete
PYTHONPATH=src python3 -m unittest discover -s tests -v
PYTHONPATH=src python3 scripts/check_plan_consistency.py
```

Do not commit:

- worker tokens,
- `.env` files,
- real evidence files under `runs/`,
- local model weights such as `.gguf`,
- real dataset manifests or patient data,
- private endpoint screenshots or raw IP-specific transcripts.

See `docs/github_publish_checklist.md` for the full checklist.

## License

No license has been selected. For the current private repository workflow, keep
it unlicensed unless the lab decides reuse and redistribution terms. Choose a
license before making any public release.
