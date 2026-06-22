# Verification Report

This report records public-safe verification state for the repository. Generated
raw evidence files stay under `runs/` and are not committed.

## Latest Verified Scope

Verified scope:

- local stdlib test suite,
- local plan consistency checks,
- local synthetic web/worker goal flow,
- two-machine direct numeric-IP smoke with PC1 and PC2,
- PC2-local `llama.cpp` readiness,
- final deployment evidence gate.

Data scope:

- synthetic examples only,
- no real patient data,
- no real fundus images.

## Expected Evidence Files

The final two-machine gate consumes:

```text
runs/direct_ip_smoke/<pc2>_readiness.json
runs/direct_ip_smoke/<pc1>_to_<pc2>_with_llm.json
```

These files must not be committed. They may contain public-safe HMAC identity
and session information, but they are operational evidence rather than source
code.

## Required Validation Commands

```bash
PYTHONPATH=src python3 scripts/validate_pc2_readiness_evidence.py \
  runs/direct_ip_smoke/<pc2>_readiness.json \
  --require-direct-bind \
  --require-llm-ready

PYTHONPATH=src python3 scripts/validate_direct_ip_evidence.py \
  runs/direct_ip_smoke/<pc1>_to_<pc2>_with_llm.json \
  --require-non-loopback \
  --require-llm-ready

PYTHONPATH=src python3 scripts/validate_deployment_evidence.py \
  --pc2-readiness runs/direct_ip_smoke/<pc2>_readiness.json \
  --direct-ip runs/direct_ip_smoke/<pc1>_to_<pc2>_with_llm.json

PYTHONPATH=src python3 scripts/pi_agent_go_no_go.py \
  --pc2-readiness runs/direct_ip_smoke/<pc2>_readiness.json \
  --direct-ip runs/direct_ip_smoke/<pc1>_to_<pc2>_with_llm.json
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
```

Latest local source result:

```text
Ran 268 tests in 96.978s
OK
```

Latest local plan result:

```text
plan_consistency=ok
red_team_cases=loaded
red_team_coverage=loaded
```

## QA/QC Status

- Unit tests: Pass, 268 tests.
- Plan consistency: Pass.
- Synthetic data only: Pass by repository contents.
- Real PHI safety: Not applicable.
- Clinical performance: Not applicable.
- Generated evidence in git: should be excluded by `.gitignore`.
- Local model weights in git: should be excluded by `.gitignore`.

## Residual Risk

- Regex and schema guardrails are not a substitute for a hospital privacy review.
- A private GitHub repository still should not contain tokens, generated
  evidence, model weights, real endpoint transcripts, or patient-adjacent data.
- Plain HTTP direct-IP demos need TLS/mTLS or an SSH tunnel before
  patient-adjacent use.
- Small-cell suppression protects the included public card formats; future
  public output types need their own complement and red-team tests.
- Local `llama.cpp` model behavior is not clinically evaluated.
