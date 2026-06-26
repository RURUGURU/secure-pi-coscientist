# GitHub Publish Checklist

## Recommended Title

Repository name:

```text
secure-pi-coscientist
```

Display title:

```text
Secure PI Co-Scientist
```

Short description:

```text
Secure PI co-scientist system with local llama.cpp, public-safe evidence cards, goal approval, and direct-IP PC1/PC2 validation.
```

Suggested topics:

```text
agentic-ai
co-scientist
local-llm
llama-cpp
healthcare-ai
privacy
guardrails
human-in-the-loop
research-system
```

Recommended visibility:

```text
Private
```

Avoid titles such as `hospital-safe-ai` or `clinical-coscientist` unless the
target deployment has completed clinical/security validation. This repository
ships synthetic examples and the secure PI harness; institution-specific data
and clinical validation are attached separately.

## Before First Push

Run:

```bash
find . -type d -name __pycache__ -prune -exec rm -rf {} +
find runs -type f ! -name .gitignore -delete
PYTHONPATH=src python3 -m unittest discover -s tests -v
PYTHONPATH=src python3 scripts/check_plan_consistency.py
```

Review live secret / host leakage first:

```bash
rg --pcre2 -n \
  "100\\.(?!64\\.0\\.0/10)[0-9]{1,3}\\.[0-9]{1,3}\\.[0-9]{1,3}|ssh [^<\\s]+@|PI_AGENT_WORKER_TOKEN=[^<\\$'\\\"]|LLAMA_CPP_BASE_URL=http://(?!127\\.0\\.0\\.1|localhost|<)|Authorization: Bearer [A-Za-z0-9._-]{8,}|/(Users|home)/[A-Za-z0-9._-]+" \
  README.md docs src scripts deploy examples frontend/src frontend/e2e \
  --glob '!docs/github_publish_checklist.md' \
  --glob '!docs/implementation_plan.md' \
  --glob '!docs/pi_agent_red_team_cases.json' \
  --glob '!docs/pi_agent_red_team_coverage.json'
```

Then review privacy canary strings separately:

```bash
rg -n "patient_id:|MRN:|/data/fundus|/private/synthetic" README.md docs src scripts tests examples
```

Expected:

- fake unsafe strings may exist in tests and red-team docs,
- `patient_id` column names may exist in synthetic/public manifest fixtures,
- public docs should use placeholders,
- generated files under `runs/` should be absent except `runs/.gitignore`,
- no model weights or datasets should be present.

## Files That Should Be Committed

- `README.md`
- `pyproject.toml`
- `src/`
- `scripts/`
- `tests/`
- `docs/`
- `examples/`
- `.gitignore`
- `CONTRIBUTING.md`
- `SECURITY.md`
- `runs/.gitignore`

## Files That Should Not Be Committed

- `.env` or `.env.*`
- `__pycache__/`
- `.pytest_cache/`
- `runs/**` generated evidence and traces
- real direct-IP evidence files
- real patient data or manifests
- local model files: `.gguf`, `.safetensors`, `.pt`, `.pth`, `.onnx`
- local `llama.cpp` build directories
- screenshots containing real endpoint details

## Suggested First Commit

```bash
git init
git add .
git status --short
git commit -m "Initial secure PI co-scientist system"
git branch -M main
git remote add origin https://github.com/<owner>/secure-pi-coscientist.git
git push -u origin main
```

Create the GitHub repository as **Private** before adding the remote.

Before `git commit`, inspect:

```bash
git status --short
git diff --cached --stat
git diff --cached -- README.md docs/ SECURITY.md CONTRIBUTING.md
```

## GitHub About Box

Use:

```text
Secure PI co-scientist system with local llama.cpp, public-safe data cards, goal approval, and direct-IP PC1/PC2 validation.
```

Website:

```text
leave blank until a real public project page exists
```

License:

```text
Keep no license for private use if reuse rights are not decided. Choose MIT, Apache-2.0, or another lab-approved license only before public release.
```

## Release Notes Template

```text
## Secure PI Co-Scientist v0.1

- Local llama.cpp-backed co-scientist CLI and web UI.
- Loopback contract check plus PC1/PC2 direct-IP secure worker path.
- Durable goal loop with approval, retry, resume, and final report.
- Deterministic PC2-local data analysis capabilities.
- Public release validator and red-team coverage.
- Synthetic examples only; no patient data included.
```

## Public Safety Statement

Use this wording in the repository description or first release:

```text
This repository ships synthetic examples and a secure PI harness. It is not a medical device, not a clinical validation package, and not approved for real PHI without a separate security review, transport-security setup, and local deployment audit.
```
