# Secure PI Co-Scientist

![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB)
![Dependencies](https://img.shields.io/badge/Dependencies-stdlib--only-0B6E4F)
![LLM](https://img.shields.io/badge/LLM-local%20llama.cpp-6B4EFF)
![Data](https://img.shields.io/badge/Data-synthetic%20only-555555)
![Tests](https://img.shields.io/badge/Tests-268%20passing-1F883D)
![Visibility](https://img.shields.io/badge/GitHub-private-lightgrey)

Secure PI Co-Scientist is a two-machine research demo for running a
co-scientist-style agent workflow with a local LLM and a strict PC1/PC2 privacy
boundary.

한국어 설명은 [docs/README.ko.md](docs/README.ko.md)를 보세요.

Read the English guide at [docs/README.en.md](docs/README.en.md).

## What It Does

The demo separates the operator machine from the private execution machine.

- **PC1** runs the browser UI, goal session, approval gate, and report viewer.
- **PC2** runs the secure worker, local `llama.cpp`, data-analysis addons,
  Sentinel/release validation, and private artifacts.
- PC1 sends safe IDs such as `manifest_id`, not private file paths.
- PC2 returns only public-safe cards, events, and reports.

## Implementation Status

Implemented and tested:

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
| Regression tests | `268` passing |

Not implemented by design:

- real fundus-image model training,
- SOTA/performance validation,
- real patient data processing,
- production TLS/mTLS setup,
- hospital security certification.

## Architecture

```mermaid
flowchart LR
  Operator["Researcher / Operator"] --> PC1["PC1 Web UI / CLI"]
  PC1 --> Goal["Goal Store + Approval Gate"]
  Goal --> Client["Remote Worker Client"]
  Client -->|"http://<pc2-private-ip>:9000"| Worker["PC2 Secure Worker"]

  subgraph Private["PC2 Private Boundary"]
    Worker --> Registry["Command Registry"]
    Registry --> Data["Data Analysis Addons"]
    Registry --> LLM["Local llama.cpp\n127.0.0.1:8080"]
    Data --> Release["Sentinel + Public Release Validator"]
    LLM --> Release
    Release --> Public["Public Cards / Events / Reports"]
  end

  Public --> Client
  Client --> Goal
```

## Quick Start

Run the local regression suite:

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

Run the Web UI:

```bash
PYTHONPATH=src python3 scripts/run_web_demo.py --host 127.0.0.1 --port 8765
```

Open:

```text
http://127.0.0.1:8765
```

## Two-Machine Demo

Use PC2 for private execution:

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

Use PC1 to validate the worker:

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

For the full operator runbook, see
[docs/direct_ip_access.md](docs/direct_ip_access.md).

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
| [docs/pi_agent_red_team_cases.json](docs/pi_agent_red_team_cases.json) | Red-team cases |
| [docs/pi_agent_red_team_coverage.json](docs/pi_agent_red_team_coverage.json) | Red-team coverage |
| [docs/verification_report.md](docs/verification_report.md) | Verification summary |
| [docs/github_publish_checklist.md](docs/github_publish_checklist.md) | Private GitHub checklist |
| [scripts/run_local_rehearsal_smoke.py](scripts/run_local_rehearsal_smoke.py) | One-machine rehearsal |
| [scripts/print_two_machine_runbook.py](scripts/print_two_machine_runbook.py) | Generated operator runbook |
| [scripts/pi_agent_go_no_go.py](scripts/pi_agent_go_no_go.py) | Final go/no-go gate |

## Safety Notice

This repository is a synthetic research demo. It is not a medical device, not a
clinical validation package, and not approved for real PHI. Before any
patient-adjacent use, add transport security, run the red-team suite in the
target environment, and complete local governance review.

## License

No license is selected. Keep this private unless reuse and redistribution terms
are decided.
