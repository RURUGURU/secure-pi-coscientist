# Verification Report

This report records public-safe verification state for the repository. Generated
raw evidence files stay under `runs/` and are not committed.

## Current Source-Verified Scope

Verified in the source checkout:

- local stdlib test suite,
- local plan consistency checks,
- local synthetic web/worker goal flow through unit tests,
- loopback contract check when run locally.

Not source-verified by committed evidence:

- raw target-environment evidence JSON files,
- live endpoint, token, host account, or private registry paths.

Live target verification:

- On 2026-06-26, a MacBook PI/Web UI role was connected to a Linux GPU secure
  worker role through a direct numeric private-overlay IP.
- PC2-local `llama.cpp` health and `/v1/models` checks passed.
- PC2 readiness evidence passed with direct bind and LLM ready.
- PC1 numeric-IP worker flow passed worker health, data analysis, report finalization,
  public artifact fetch, and LLM proposal.
- Worker token rotation was tested; the rotated token passed the worker flow,
  a wrong token returned `unauthorized`, and a non-allowlisted caller returned
  `client_not_allowed`.
- Web UI token mode was tested; `/api/health` reported `auth_required=true`,
  tokenless goal creation returned `401`, and the token-authenticated UI flow
  completed.
- SSH tunnel mode was tested with a temporary PC2-loopback worker and a local
  forwarded PC1 port; worker health, data analysis, report finalization,
  public artifact fetch, and LLM proposal passed through the tunnel.
- PC2 reboot recovery prerequisites were checked through a public-safe checker:
  user linger was enabled, the worker user service was enabled/active, and the
  GPU `llama.cpp` container restart policy was set to `unless-stopped`.
- An actual PC2 reboot was not performed in the checkpoint because active login
  sessions were present; the active-login gate correctly reported
  `reboot_safety=not_ready`.
- A non-destructive recovery drill was performed: the demo worker user service
  was restarted, the demo `llama.cpp` container was restarted, PC2 readiness
  returned `ok`, PC1 post-reboot smoke returned `ok`, and go/no-go returned
  `ready`.
- `pi_agent_go_no_go.py` returned `go_no_go_status=ready`.
- Raw evidence files remain under `runs/` and are intentionally not committed.
- README-facing short screenshots are committed under `docs/assets/screenshots/*-short.png`
  and regenerated with
  `cd frontend && PI_AGENT_UI_URL=http://127.0.0.1:8765 npm run capture:docs`;
  the capture script uses viewport/panel clips instead of full-page screenshots.

Data scope:

- synthetic examples only,
- no real patient data,
- no real fundus images.

## Expected Evidence Files

The final split-PC direct-IP gate must consume freshly generated target-environment
evidence:

```text
runs/direct_ip_check/<pc2>_readiness.json
runs/direct_ip_check/<pc1>_to_<pc2>_with_llm.json
```

These files must not be committed. They may contain public-safe HMAC identity
and session information, but they are operational evidence rather than source
code. A clean source checkout is expected to contain only `runs/.gitignore`.

## Required Validation Commands

```bash
PYTHONPATH=src python3 scripts/validate_pc2_readiness_evidence.py \
  runs/direct_ip_check/<pc2>_readiness.json \
  --require-direct-bind \
  --require-llm-ready

# Optional strict release gate: require PC2 evidence from a clean git checkout.
PYTHONPATH=src python3 scripts/validate_pc2_readiness_evidence.py \
  runs/direct_ip_check/<pc2>_readiness.json \
  --require-direct-bind \
  --require-llm-ready \
  --require-source-traceable

PYTHONPATH=src python3 scripts/validate_direct_ip_evidence.py \
  runs/direct_ip_check/<pc1>_to_<pc2>_with_llm.json \
  --require-non-loopback \
  --require-llm-ready

PYTHONPATH=src python3 scripts/validate_deployment_evidence.py \
  --pc2-readiness runs/direct_ip_check/<pc2>_readiness.json \
  --direct-ip runs/direct_ip_check/<pc1>_to_<pc2>_with_llm.json

PYTHONPATH=src python3 scripts/validate_deployment_evidence.py \
  --pc2-readiness runs/direct_ip_check/<pc2>_readiness.json \
  --direct-ip runs/direct_ip_check/<pc1>_to_<pc2>_with_llm.json \
  --require-source-traceable

PYTHONPATH=src python3 scripts/pi_agent_go_no_go.py \
  --pc2-readiness runs/direct_ip_check/<pc2>_readiness.json \
  --direct-ip runs/direct_ip_check/<pc1>_to_<pc2>_with_llm.json \
  --reboot-recovery runs/direct_ip_check/<pc2>_reboot_recovery.json \
  --post-reboot-direct-ip runs/direct_ip_check/<pc1>_post_reboot_direct.json \
  --require-reboot-recovery

PYTHONPATH=src python3 scripts/pi_agent_go_no_go.py \
  --pc2-readiness runs/direct_ip_check/<pc2>_readiness.json \
  --direct-ip runs/direct_ip_check/<pc1>_to_<pc2>_with_llm.json \
  --reboot-recovery runs/direct_ip_check/<pc2>_reboot_recovery.json \
  --post-reboot-direct-ip runs/direct_ip_check/<pc1>_post_reboot_direct.json \
  --require-reboot-recovery \
  --require-source-traceable
```

Ready output:

```text
evidence_status=ok
deployment_evidence_status=ok
go_no_go_status=ready
```

## Regression Suite

Run before release:

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
PYTHONPATH=src python3 scripts/check_plan_consistency.py
cd frontend && npm run build
PI_AGENT_UI_URL=http://127.0.0.1:8765 npm run smoke:ui
PI_AGENT_UI_URL=http://127.0.0.1:8765 npm run capture:docs
```

Current local source result:

```text
OK
```

Runtime is environment-dependent and is not an acceptance criterion.

Current local plan result:

```text
plan_consistency=ok
red_team_cases=loaded
red_team_coverage=loaded
```

PC2 reboot recovery prerequisite check:

```bash
PYTHONPATH=src python3 scripts/check_pc2_reboot_recovery.py \
  --session-id <public-session-id> \
  --evidence-out runs/direct_ip_check/pc2_reboot_readiness.json
```

Run `--fail-on-active-logins` immediately before an actual reboot. If extra
login sessions are present, treat `reboot_safety=not_ready` as an
operator-safety stop rather than a worker recovery failure. The checker reports
only public-safe counts such as `current_user_login_sessions_count`,
`other_user_login_sessions_count`, and `tmux_login_sessions_count`; it does not
print login usernames, tty names, remote hosts, tokens, or private paths.

PC1 post-reboot target-network evidence:

```bash
PYTHONPATH=src python3 scripts/run_post_reboot_worker_smoke.py \
  --connection-env-file ./pc1-connection.env \
  --session-id post-reboot-smoke
```

This wraps `run_remote_ui_demo.py --check-only` and the full target-network
worker contract check, then writes post-reboot evidence under `runs/`.

## QA/QC Status

- Unit tests: Pass when the source validation command exits with `OK`.
- Plan consistency: Pass.
- Synthetic data only: Pass by repository contents.
- Real PHI safety: Not applicable.
- Clinical performance: Not applicable.
- Generated evidence in git: should be excluded by `.gitignore`.
- Local model weights in git: should be excluded by `.gitignore`.
- Split-PC direct-IP evidence: Pass on the 2026-06-26 target run; rerun per target network.
- PC2 reboot recovery prerequisites: Pass on the 2026-06-26 target run.
- PC2 non-destructive restart recovery drill: Pass on the 2026-06-26 target run.
- Actual PC2 reboot recovery: required for target release evidence through
  `--require-reboot-recovery`; do not claim release-ready if post-reboot smoke
  evidence is missing or stale.

## Residual Risk

- Regex and schema guardrails are not a substitute for a hospital privacy review.
- A private GitHub repository still should not contain tokens, generated
  evidence, model weights, real endpoint transcripts, or patient-adjacent data.
- Plain HTTP direct-IP runs are blocked by default in PC1 tooling. Prefer SSH
  tunnel loopback or TLS/mTLS; use `--allow-insecure-http` only for reviewed
  synthetic diagnostics.
- Small-cell suppression protects the included public card formats; future
  public output types need their own complement and red-team tests.
- Local `llama.cpp` model behavior is not clinically evaluated.
