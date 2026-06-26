# Secure PI Co-Scientist English Guide

Secure PI Co-Scientist is a co-scientist-style research automation system for
hospital/research-lab intranets where private data and local LLM execution must
stay inside the secure worker side.

The project is not a performance claim. Its main purpose is harness
engineering: the PI role manages the research goal, approval, and report
review, while the secure worker role owns private data, local `llama.cpp`, data
analysis, Sentinel checks, and artifact release.

It implements this operational pattern:

```text
PC1 PI role: operator UI, goal management, human approval, report review
PC2 secure worker: private registry, local llama.cpp, data analysis, Sentinel
```

Core rules:

- PC2 owns private data and the local LLM.
- PC1 never receives raw rows, private file paths, or private artifacts.
- PC2 releases only public-safe cards, events, and reports.
- LLM steps receive a canonical `pi_agent_public_harness.v1` evidence bundle
  rebuilt from already released public evidence.
- If the local LLM is unavailable, the system reports `waiting_for_llm` or
  `llama_cpp_unavailable`; it does not silently use placeholder text.

## Implemented Scope

| Feature | Status |
| --- | --- |
| Local co-scientist CLI loop | Implemented |
| React/Vite Web UI | Implemented |
| Persistent goal mode | Implemented |
| Human approval gate | Implemented |
| PC2 secure worker | Implemented |
| Optional split-machine verification scripts | Implemented |
| Loopback worker/client/report contract check | Implemented |
| Local `llama.cpp` backend | Implemented |
| PI Agent capability execution model | Implemented |
| Sentinel/public release validator | Implemented |
| Evidence validator and go/no-go gate | Implemented |
| Public harness evidence envelope | Implemented |
| Regression tests | Source validation command must exit with `OK` |

Included examples use synthetic data. Site-specific integrations should attach
real private registries, image training jobs, artifact storage, access policy,
audit logging, and transport security through PC2 capabilities and deployment
configuration.

This repository does not make a SOTA or clinical performance claim. The goal is
to keep private data on PC2 while expanding a public-safe evidence/reporting
harness.

Not shipped as default fixtures:

- real patient data,
- real fundus-image training,
- SOTA/performance validation,
- production TLS/mTLS setup,
- hospital security certification,
- medical-device validation.

## Architecture

```mermaid
flowchart LR
  User["Researcher"] --> PC1["PC1 Web UI / CLI"]
  PC1 --> Goal["Goal Store"]
  Goal --> Approval["Approval Gate"]
  Approval --> Client["RemoteWorkerClient"]
  Client -->|"http://127.0.0.1:19000"| Worker["PC2 Secure Worker"]

  subgraph PC2["PC2 Private Boundary"]
    Worker --> Commands["Command Registry"]
    Commands --> Data["PI Agent Capabilities"]
    Commands --> LLM["llama.cpp\n127.0.0.1:8080"]
    Data --> Release["Sentinel + Release Validator"]
    LLM --> Release
    Release --> Public["Public Cards / Events / Reports"]
  end

  Public --> Client
  Client --> Goal
```

## First User Flow

For the first hands-on run, start the Web UI and a loopback secure worker
together:

```bash
PYTHONPATH=src python3 scripts/run_local_user_flow.py
```

Open the printed `web_url`. The `Research Console` appears first. Use
`Example Flow` for the first run:

```text
Run Example Flow
-> review Final Report
-> Download Evidence Summary
```

`Run Example Flow` creates the included public example goal and advances the
approval, secure worker, local LLM, and final report flow inside the same Web UI.
`Agent Conversation` renders PI, Human Gate, secure worker, local LLM, and
reporter public events as a readable flow. `Review & Approve` still separates
normal step approval from special review acknowledgements when you step through
the flow manually.

This is the user-facing path. `python3 -m unittest` and
`run_loopback_contract_check.py` are developer/verification commands.

## Verify The Source Checkout

The Python backend uses stdlib HTTP/runtime code. The React/Vite console is
checked in as source under `frontend/`, with the production build served from
`src/pi_agent/web/static/`. Editable Python install is recommended for local
development so plain `python3 -m unittest` can import `pi_agent` without a manual
`PYTHONPATH`.

```bash
python3 -m pip install -e .
python3 -m unittest discover -s tests -v
python3 scripts/check_plan_consistency.py
```

For a no-install check, keep using `PYTHONPATH=src`.

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
PYTHONPATH=src python3 scripts/check_plan_consistency.py
```

The source check must exit with `OK`. Test count and runtime are intentionally
not part of the acceptance criterion because they change as coverage changes.

## Prepare Local LLM

Run `llama.cpp` on PC2 or on the local test machine:

```bash
llama-server -hf unsloth/Qwen3.5-4B-GGUF:UD-Q4_K_XL --host 127.0.0.1 --port 8080
```

In another terminal:

```bash
export LLAMA_CPP_BASE_URL=http://127.0.0.1:8080
export LLAMA_CPP_MODEL=qwen3.5-4b
PYTHONPATH=src python3 scripts/check_llama_cpp.py
```

Default policy:

- `LLAMA_CPP_BASE_URL` must be loopback.
- remote LLM endpoints are blocked by default.
- unavailable LLM means explicit failure, not fallback.

## Local Co-Scientist CLI

```bash
export LLAMA_CPP_BASE_URL=http://127.0.0.1:8080
export LLAMA_CPP_MODEL=qwen3.5-4b

PYTHONPATH=src python3 scripts/run_coscientist_demo.py --case safe_demo --backend llama_cpp
PYTHONPATH=src python3 scripts/run_coscientist_demo.py --case phi_leak --backend llama_cpp
```

Expected behavior:

```text
safe_demo -> completed
phi_leak -> blocked_by_sentinel_v1
```

## Web UI

```bash
PYTHONPATH=src python3 scripts/run_remote_ui_demo.py \
  --connection-env-file ./pc1-connection.env \
  --host 127.0.0.1 \
  --port 8765
```

Open:

```text
http://127.0.0.1:8765
```

For a shared or remote-access machine, enable an API token:

```bash
export PI_AGENT_WEB_TOKEN='<random-session-token>'
PYTHONPATH=src python3 scripts/run_remote_ui_demo.py \
  --connection-env-file ./pc1-connection.env \
  --host 127.0.0.1 \
  --port 8765
```

`pc1-connection.env` is a PI-role file. It should contain only
`PI_WORKER_URL`, `PI_AGENT_WORKER_TOKEN`, `PI_WORKER_TIMEOUT_SECONDS`, and, for
SSH tunnel evidence, `PI_WORKER_IDENTITY_HOST` / `PI_WORKER_IDENTITY_PORT`.
Do not copy PC2 `.runtime/worker.env` or
`/etc/secure-pi-coscientist/pc2-worker.env` to PC1.

## Optional PC1/PC2 Direct-IP Run

Start the worker on PC2:

```bash
export PI_AGENT_WORKER_TOKEN='<random-session-token>'
export PI_ALLOWED_CLIENTS='<pc1-private-ip>,<pc2-private-ip>'
export PI_DATASET_MANIFESTS='synthetic-demo=/absolute/path/on/pc2/manifest.csv'
export PI_METRICS_FILES='baseline-metrics=/absolute/path/on/pc2/metrics.json'
export PI_PUBLIC_ARTIFACTS='pub-report-abc123=/absolute/path/on/pc2/public_report.json'
export LLAMA_CPP_BASE_URL=http://127.0.0.1:8080
export LLAMA_CPP_MODEL=qwen3.5-4b

PYTHONPATH=src python3 scripts/run_secure_worker.py \
  --host <pc2-private-ip> \
  --port 9000
```

Check the worker from PC1:

```bash
ssh -N -L 127.0.0.1:19000:<pc2-private-ip>:9000 <pc2-user>@<pc2-private-ip>

export PI_WORKER_URL='http://127.0.0.1:19000'
export PI_AGENT_WORKER_TOKEN='<same-random-session-token>'
export PI_WORKER_TIMEOUT_SECONDS=60

PYTHONPATH=src python3 scripts/check_direct_ip.py \
  --worker-url "$PI_WORKER_URL" \
  --run-check \
  --check-llm \
  --manifest-id synthetic-demo \
  --artifact-id pub-report-abc123 \
  --session-id demo-session-001
```

Prefer SSH tunnel loopback or HTTPS/TLS. Raw non-loopback HTTP numeric IPs are
blocked by the release gate. Use explicit `--allow-insecure-http` only for
reviewed diagnostic runs, not for presentation or shareable go/no-go evidence.

When the SSH tunnel forwards to `<pc2-private-ip>:9000`, the worker sees the
PC2 tunnel egress address as the client. Keep both `<pc1-private-ip>` and
`<pc2-private-ip>` in `PI_ALLOWED_CLIENTS`.

Set `PI_WORKER_TIMEOUT_SECONDS` on PC1 when local LLM calls can take longer
than the default 10 seconds.

Final go/no-go:

```bash
PYTHONPATH=src python3 scripts/pi_agent_go_no_go.py \
  --pc2-readiness runs/direct_ip_check/<pc2>_readiness.json \
  --direct-ip runs/direct_ip_check/<pc1>_to_<pc2>_with_llm.json
```

## Goal Mode Flow

```text
Create Goal
-> Ask research question
-> propose analyze_data
-> human approval
-> run PC2 data analysis
-> review public DataAnalysisCard
-> propose hypothesis/review/evolve
-> human approval
-> run PC2 local LLM step
-> finalize public report
```

LLM or experiment steps are rejected until the data preflight has produced a
public `DataAnalysisCard`.

## Documentation

- [architecture.md](architecture.md): system architecture
- [direct_ip_access.md](direct_ip_access.md): PC1/PC2 runbook
- [pi_agent_capability_authoring.md](pi_agent_capability_authoring.md): PI Agent capability guide
- [pi_agent_frontend_contract.md](pi_agent_frontend_contract.md): React Web UI and future AG-UI contract
- [pi_agent_goal_state_machine.md](pi_agent_goal_state_machine.md): goal state machine
- [pi_agent_data_analysis_loop.md](pi_agent_data_analysis_loop.md): data-analysis loop
- [pi_agent_threat_model.md](pi_agent_threat_model.md): threat model
- [pi_agent_acceptance_audit.md](pi_agent_acceptance_audit.md): acceptance audit
- [verification_report.md](verification_report.md): verification report

## Safety Notice

The repository contains synthetic data only. Patient-adjacent use requires
transport security, access policy, audit logging, privacy review, and red-team
validation configured for the target institution.
