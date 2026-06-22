<div align="center">
  <img src="docs/assets/secure-pi-coscientist-banner.svg" alt="Secure PI Co-Scientist banner" width="100%">

  <h1>Secure PI Co-Scientist</h1>

  <p>
    <strong>Privacy-first, local-LLM co-scientist demo for two-machine research workflows.</strong>
  </p>

  <p>
    <a href="docs/README.ko.md"><strong>한국어 가이드</strong></a>
    ·
    <a href="docs/README.en.md"><strong>English Guide</strong></a>
    ·
    <a href="docs/architecture.md"><strong>Architecture</strong></a>
    ·
    <a href="docs/direct_ip_access.md"><strong>PC1/PC2 Runbook</strong></a>
  </p>

  <p>
    <img alt="Python" src="https://img.shields.io/badge/Python-3.10%2B-3776AB?style=for-the-badge&logo=python&logoColor=white">
    <img alt="Dependencies" src="https://img.shields.io/badge/Dependencies-stdlib--only-0B6E4F?style=for-the-badge">
    <img alt="LLM" src="https://img.shields.io/badge/LLM-local%20llama.cpp-6B4EFF?style=for-the-badge">
    <img alt="Tests" src="https://img.shields.io/badge/Tests-268%20passing-1F883D?style=for-the-badge">
  </p>

  <p>
    <img alt="Data" src="https://img.shields.io/badge/Data-synthetic%20only-555555?style=flat-square">
    <img alt="Network" src="https://img.shields.io/badge/Network-direct%20numeric%20IP-2F6FED?style=flat-square">
    <img alt="Security" src="https://img.shields.io/badge/Security-public%20release%20validator-B42318?style=flat-square">
    <img alt="Visibility" src="https://img.shields.io/badge/GitHub-private-lightgrey?style=flat-square">
  </p>
</div>

---

## Why This Exists

Commercial or external LLMs are hard to use in patient-adjacent hospital
workflows. This project demonstrates a smaller architecture where the research
operator and the private execution environment are separated:

| Machine | Responsibility | Private Data Access |
| --- | --- | --- |
| **PC1** | Web UI, goal session, human approval, report review | No |
| **PC2** | secure worker, local `llama.cpp`, data analysis, Sentinel, artifacts | Yes |

PC1 sends safe IDs such as `manifest_id`. PC2 resolves private files locally and
releases only public-safe cards, events, reports, and opaque artifact refs.

## Feature Highlights

| Capability | What is implemented |
| --- | --- |
| **Local LLM boundary** | PC2-local `llama.cpp`; no silent fallback when unavailable |
| **PI-style goal loop** | durable goal state, proposal, approval, retry, resume, final report |
| **Secure worker** | token auth, PC1 allowlist, safe command registry |
| **Data analysis lane** | deterministic preflight, leakage checks, metrics, error analysis |
| **Sentinel and release gate** | blocks patient IDs, paths, tokens, unsafe URLs, small-cell leaks |
| **Evidence gates** | PC2 readiness, PC1 direct-IP smoke, deployment validator, go/no-go |
| **No package burden** | Python stdlib-only project code |

## Implementation Status

This repository is implemented and tested for the synthetic demo scope.

| Area | Status |
| --- | --- |
| Local co-scientist CLI loop | Done |
| stdlib Web UI and goal API | Done |
| PC2 secure worker | Done |
| Direct numeric-IP PC1/PC2 smoke checks | Done |
| Local `llama.cpp` backend boundary | Done |
| Durable goal, approval, retry, resume | Done |
| Deterministic data-analysis addons | Done |
| Public release validator and Sentinel checks | Done |
| Evidence validators and go/no-go gate | Done |
| Regression suite | `268` tests passing |

Not claimed:

- real patient-data processing,
- real fundus-image training,
- SOTA or clinical-performance validation,
- production TLS/mTLS deployment,
- hospital security certification,
- medical-device readiness.

## Architecture At A Glance

```mermaid
flowchart LR
  Operator["Researcher / Operator"] --> PC1["PC1 Web UI / CLI"]
  PC1 --> Goal["Goal Store + Approval Gate"]
  Goal --> Client["RemoteWorkerClient"]
  Client -->|"http://<pc2-private-ip>:9000"| Worker["PC2 Secure Worker"]

  subgraph Private["PC2 Private Boundary"]
    Worker --> Registry["Command Registry"]
    Registry --> Data["Data Analysis Addons"]
    Registry --> LLM["Local llama.cpp<br/>127.0.0.1:8080"]
    Data --> Release["Sentinel + Public Release Validator"]
    LLM --> Release
    Release --> Public["Public Cards / Events / Reports"]
  end

  Public --> Client
  Client --> Goal
```

## Quick Start

Run the regression suite:

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
PYTHONPATH=src python3 scripts/check_plan_consistency.py
```

Start a local `llama.cpp` server:

```bash
llama-server -hf unsloth/Qwen3.5-4B-GGUF:UD-Q4_K_XL --host 127.0.0.1 --port 8080
```

Run the local co-scientist demo:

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

Run the Web UI:

```bash
PYTHONPATH=src python3 scripts/run_web_demo.py --host 127.0.0.1 --port 8765
```

Open:

```text
http://127.0.0.1:8765
```

## Two-Machine Demo

PC2 runs private execution:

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

PC1 validates the worker:

```bash
export PI_WORKER_URL='http://<pc2-private-ip>:9000'
export PI_AGENT_WORKER_TOKEN='<same-random-session-token>'

PYTHONPATH=src python3 scripts/check_direct_ip.py \
  --worker-url "$PI_WORKER_URL" \
  --run-smoke \
  --check-llm \
  --manifest-id synthetic-demo \
  --artifact-id pub-report-abc123 \
  --session-id demo-session-001
```

Use the full operator guide in
[docs/direct_ip_access.md](docs/direct_ip_access.md) for readiness evidence and
final go/no-go validation.

## Workflow

```text
Create Goal
-> Ask research question
-> propose analyze_data
-> human approval
-> PC2 data preflight
-> public DataAnalysisCard
-> propose hypothesis / review / evolve
-> human approval
-> PC2 local LLM step
-> finalize public report
```

LLM and experiment steps are rejected until a public data-preflight card exists.

## Documentation

| Document | Purpose |
| --- | --- |
| [docs/README.ko.md](docs/README.ko.md) | Korean full guide |
| [docs/README.en.md](docs/README.en.md) | English full guide |
| [docs/architecture.md](docs/architecture.md) | System architecture |
| [docs/implementation_plan.md](docs/implementation_plan.md) | Implementation phases |
| [docs/direct_ip_access.md](docs/direct_ip_access.md) | PC1/PC2 direct-IP runbook |
| [docs/pi_agent_addon_authoring.md](docs/pi_agent_addon_authoring.md) | Addon authoring guide |
| [docs/pi_agent_goal_state_machine.md](docs/pi_agent_goal_state_machine.md) | Goal lifecycle |
| [docs/pi_agent_data_analysis_loop.md](docs/pi_agent_data_analysis_loop.md) | Data-analysis loop |
| [docs/pi_agent_threat_model.md](docs/pi_agent_threat_model.md) | Threat model |
| [docs/pi_agent_acceptance_audit.md](docs/pi_agent_acceptance_audit.md) | Acceptance audit |
| [docs/pi_agent_red_team_cases.json](docs/pi_agent_red_team_cases.json) | Red-team case registry |
| [docs/pi_agent_red_team_coverage.json](docs/pi_agent_red_team_coverage.json) | Red-team evidence map |
| [docs/verification_report.md](docs/verification_report.md) | Verification summary |
| [docs/github_publish_checklist.md](docs/github_publish_checklist.md) | Private GitHub checklist |
| [scripts/run_local_rehearsal_smoke.py](scripts/run_local_rehearsal_smoke.py) | One-machine rehearsal |
| [scripts/print_two_machine_runbook.py](scripts/print_two_machine_runbook.py) | Generated PC1/PC2 commands |
| [scripts/pi_agent_go_no_go.py](scripts/pi_agent_go_no_go.py) | Final deployment gate |

## Repository Layout

```text
src/pi_agent/
  addons/       data-analysis and report addons
  contracts/    public card/report validators
  goals/        durable goal store and approval logic
  llm/          llama.cpp backend
  remote/       PC1 remote worker client
  web/          stdlib Web UI/API
  worker/       PC2 secure worker

scripts/        runbooks, preflights, smoke checks, validators
docs/           bilingual guides, architecture, threat model, audit docs
examples/       synthetic manifests, metrics, public artifacts
tests/          stdlib unittest suite
```

## Safety Notice

This repository is a synthetic research demo. It is not a medical device, not a
clinical validation package, and not approved for real PHI. Before any
patient-adjacent use, add transport security, run red-team checks in the target
environment, and complete local governance review.

## License

No license is selected. Keep this repository private unless reuse and
redistribution terms are decided.
