# Implementation Plan

This plan is the public, GitHub-facing implementation guide for Secure PI
Co-Scientist.

## Objective

Build and maintain a reproducible co-scientist harness where:

- PC1 coordinates goals and approvals.
- PC2 performs private data analysis and local LLM calls.
- PC1 receives only public-safe cards, events, reports, and opaque IDs.
- LLM-backed steps receive a canonical public evidence envelope, not private
  rows or caller-authored prompt text.
- Direct-IP deployment readiness is proven through public-safe evidence files.

## Fixed Scope

In scope:

- stdlib-only Python server/client code,
- React/Vite operator console source and checked-in production static build,
- local `llama.cpp` backend,
- synthetic examples,
- optional direct numeric-IP PC1/PC2 worker access,
- loopback worker/client/report contract check,
- PI Agent capability execution model,
- durable goal state,
- public release validation,
- public harness evidence envelope,
- go/no-go evidence checks.

Not shipped as default fixtures or integrations:

- real patient data,
- institution-specific fundus image training jobs,
- commercial LLM calls with patient-adjacent data,
- cloud deployment,
- public internet exposure,
- automatic model installation.

## Phase 1: Local Agent Harness

Acceptance:

- `safe_demo` completes with local `llama.cpp`.
- `phi_leak` is blocked before runner execution.
- trace events include objective, hypothesis, Sentinel, review, evolved
  hypothesis, toy result, and report.
- unavailable `llama.cpp` is reported without fallback.

Verification:

```bash
PYTHONPATH=src python3 scripts/run_coscientist_demo.py --case safe_demo --backend llama_cpp
PYTHONPATH=src python3 scripts/run_coscientist_demo.py --case phi_leak --backend llama_cpp
```

## Phase 2: Public Contracts

Acceptance:

- every public card/report/event passes recursive release validation,
- patient identifiers, local paths, tokens, URL-like text, private artifact IDs,
  row-level tables, and unsuppressed small cells are rejected,
- public artifact references are opaque.

Verification:

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

## Phase 3: PC2 Worker

Acceptance:

- `/api/health` returns `ok`,
- `/api/worker/step` requires bearer token,
- non-allowlisted clients are rejected,
- unknown commands are rejected before dispatch,
- deterministic commands work without LLM,
- LLM commands return `waiting_for_llm` when `llama.cpp` is down.

Verification:

```bash
PI_AGENT_WORKER_TOKEN='<random-session-token>' \
PI_ALLOWED_CLIENTS='127.0.0.1' \
PI_DATASET_MANIFESTS="synthetic-demo=$PWD/examples/synthetic_fundus_manifest.csv" \
PI_METRICS_FILES="baseline-metrics=$PWD/examples/synthetic_metrics.json" \
PI_PUBLIC_ARTIFACTS="pub-report-abc123=$PWD/examples/public_report_artifact.json" \
PYTHONPATH=src python3 scripts/run_secure_worker.py \
  --host 127.0.0.1 \
  --port 9000 \
  --allow-client 127.0.0.1
```

## Phase 4: Optional Direct-IP Evidence

Acceptance:

- PC2 readiness evidence proves direct bind, PC1 allowlist, registered files,
  public artifact safety, and local LLM readiness.
- PC1 direct-IP check evidence proves worker health, data analysis, public
  artifact fetch, and LLM readiness.
- evidence files match the same public session ID and token-HMAC worker identity.
- final gate prints `go_no_go_status=ready`.

Verification:

```bash
PYTHONPATH=src python3 scripts/validate_deployment_evidence.py \
  --pc2-readiness runs/direct_ip_check/<pc2>_readiness.json \
  --direct-ip runs/direct_ip_check/<pc1>_to_<pc2>_with_llm.json

PYTHONPATH=src python3 scripts/pi_agent_go_no_go.py \
  --pc2-readiness runs/direct_ip_check/<pc2>_readiness.json \
  --direct-ip runs/direct_ip_check/<pc1>_to_<pc2>_with_llm.json
```

## Phase 5: Goal Mode

Acceptance:

- a plain user question creates an `analyze_data` proposal,
- execution requires exact human approval,
- worker failures move the goal to blocked or waiting state,
- resume preserves approved step state,
- final report requires current public evidence,
- completed goals reject late mutation.
- LLM-backed proposals contain `pi_agent_public_harness.v1` evidence bundles
  rebuilt from released public cards/events.

Verification:

```bash
PYTHONPATH=src python3 -m unittest tests.test_goal_loop tests.test_web_goal_flow -v
```

## Phase 6: Documentation And Release Hygiene

Acceptance:

- README names the purpose, architecture, command flow, requirements, and usage.
- direct-IP runbook uses placeholders only.
- generated `runs/` evidence is ignored.
- model weights and local datasets are ignored.
- no committed docs contain real worker token, real patient data, or local
  absolute paths.

Verification:

```bash
PYTHONPATH=src python3 scripts/check_plan_consistency.py
rg --pcre2 -n \
  "PI_AGENT_WORKER_TOKEN=[^<\\$'\\\"]|LLAMA_CPP_BASE_URL=http://(?!127\\.0\\.0\\.1|localhost|<)|Authorization: Bearer [A-Za-z0-9._-]{8,}|/(Users|home)/[A-Za-z0-9._-]+" \
  README.md docs src scripts deploy examples frontend/src frontend/e2e \
  --glob '!docs/github_publish_checklist.md' \
  --glob '!docs/implementation_plan.md' \
  --glob '!docs/pi_agent_red_team_cases.json' \
  --glob '!docs/pi_agent_red_team_coverage.json'
```

The `rg` command is a review aid. Test fixtures may intentionally include fake
unsafe strings to prove redaction behavior; do not commit real unsafe strings.

## Development Rules

- Keep PC1 orchestration thin.
- Put private-data work inside PC2 worker commands.
- Add a public contract before adding a new public output type.
- Add regression tests before broadening an endpoint.
- Fail closed on missing LLM, unsafe worker URL, missing token, or invalid
  release payload.
- Do not add a public fake-response backend.

## Ready Criteria

The source checkout is ready for local execution when:

- full unittest suite passes,
- plan consistency passes,
- loopback contract check passes.

It is ready for a PC1/PC2 direct-IP run only when:

- PC2 readiness validates under `--require-direct-bind --require-llm-ready`,
- PC1 direct-IP check validates under `--require-non-loopback --require-llm-ready`,
- final go/no-go returns `go_no_go_status=ready`,
- generated evidence files remain outside git.
