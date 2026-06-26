# PI Agent Direct-IP Access

This checklist is for the planned PC1/PC2 deployment. It does not require DNS, proxy, or public exposure tooling; PC1 connects to PC2 by numeric IP.

## Roles

- PC1: operator UI, question intake, critic/reviewer, report viewing.
- PC2: secure worker, local `llama.cpp`, local data analysis, Sentinel, experiment runner, private artifacts.

Patient data, local file paths, raw images, row-level tables, and private traces stay on PC2. PC1 receives only sanitized messages, aggregate analysis cards, public trace events, and final reports.

## Network Shape

```text
PC1 browser / CLI
  -> http://127.0.0.1:19000
  -> PC2 secure worker
  -> http://127.0.0.1:8080
  -> PC2 llama.cpp
```

The local LLM endpoint should bind only to loopback on PC2:

```bash
llama-server -hf unsloth/Qwen3.5-4B-GGUF:UD-Q4_K_XL --host 127.0.0.1 --port 8080 -ngl 99
```

If the host has Docker NVIDIA runtime but no local CUDA toolkit, use the CUDA
server image and keep the endpoint on PC2 loopback:

```bash
docker run -d --name pi-agent-llama-gpu --gpus all --network host \
  -v "$HOME/.cache/huggingface:/root/.cache/huggingface" \
  ghcr.io/ggml-org/llama.cpp:server-cuda \
  -hf unsloth/Qwen3.5-4B-GGUF:UD-Q4_K_XL \
  --host 127.0.0.1 --port 8080 \
  -c 2048 -ngl 99 --reasoning off --reasoning-budget 0 -n 512
```

The worker may bind to a specific direct interface when it is protected by a token, a PC1 IP allowlist, and a firewall. Valid direct-run addresses are RFC1918 LAN IPs or numeric private overlay IPs in `100.64.0.0/10`; public IPs and DNS names are still rejected:

```bash
export PI_AGENT_WORKER_TOKEN='<random-session-token>'
export PI_ALLOWED_CLIENTS='<pc1-ip>'
export PI_DATASET_MANIFESTS='synthetic-demo=/absolute/path/on/pc2/manifest.csv'
export PI_METRICS_FILES='baseline-metrics=/absolute/path/on/pc2/metrics.json'
export LLAMA_CPP_BASE_URL=http://127.0.0.1:8080
export LLAMA_CPP_MODEL=qwen3.5-4b
PYTHONPATH=src python3 scripts/run_secure_worker.py \
  --host <pc2-direct-ip> \
  --port 9000
```

The PC2 worker process supports `/api/health` and `/api/worker/step`. The PC1 web process can create a durable goal, propose one step, approve it, and run the approved step against the configured PC2 worker.

For PC1 Web UI sessions that call a local LLM through PC2, set
`PI_WORKER_TIMEOUT_SECONDS=60` before starting `scripts/run_remote_ui_demo.py`.
The default is 10 seconds, which can be too short for the first llama.cpp
request on small or cold systems.

`--worker-url` and `PI_WORKER_URL` are base URLs only. Prefer an SSH tunnel
loopback URL such as `http://127.0.0.1:19000` or an HTTPS/TLS worker endpoint.
Do not include `/api/health`, `/api/worker/step`, query strings, fragments, DNS
names, public IPs, or URL userinfo. This keeps worker tokens out of URLs and
keeps direct-IP evidence public-safe enough for operator review.

Guidance mode without `--worker-url` may print local IP candidates to help the operator pick an address. Once `--worker-url` is supplied for a health check or contract check, `check_direct_ip.py` does not echo the raw worker URL, host, port, local candidate list, raw `/api/health` response body, or raw worker-step failure payloads; evidence stores only the token-HMAC `worker_identity`.

Plain HTTP over a non-loopback numeric IP is blocked by default in PC1 tooling.
Use TLS/mTLS or an SSH tunnel over the direct IP. If an isolated synthetic lab
diagnostic truly needs raw HTTP, pass `--allow-insecure-http` explicitly and do
not use that evidence as a patient-adjacent release gate. Do not compensate for
missing transport protection by sending raw patient data to PC1; raw patient
data still stays on PC2.

## SSH Tunnel Option

Preferred PC1 access uses an SSH tunnel. In this mode PC1 talks to a local
forwarded port, the tunnel target is still the numeric PC2 IP, and PC2 keeps
`llama.cpp` on loopback.

PC2 loopback worker:

```bash
cd ~/secure-pi-coscientist
set -a
. .runtime/worker.env
set +a

export PI_AGENT_PC2_BIND_HOST=127.0.0.1
export PI_AGENT_WORKER_PORT=9101
export PI_ALLOWED_CLIENTS=127.0.0.1
deploy/pc2/run-worker-from-env.sh
```

PC1 tunnel:

```bash
ssh -N -L 127.0.0.1:19100:127.0.0.1:9101 <pc2-ssh-alias>
```

PC1 Web UI:

```bash
export PI_AGENT_WORKER_TOKEN='<same-worker-token>'
export PI_AGENT_WEB_TOKEN='<web-ui-token>'
PYTHONPATH=src python3 scripts/run_remote_ui_demo.py \
  --worker-url http://127.0.0.1:19100 \
  --host 127.0.0.1 \
  --port 8765
```

This tunnel mode is useful for safer operator demos. It is not a replacement
for final numeric-IP deployment evidence because the worker URL observed by PC1
is loopback.

## Token Rotation

Rotate `PI_AGENT_WORKER_TOKEN` whenever a demo is shared, copied, or suspected
to have leaked.

PC2:

```bash
cd ~/secure-pi-coscientist
cp .runtime/worker.env ".runtime/worker.env.bak.$(date +%Y%m%d%H%M%S)"

NEW_TOKEN="$(python3 - <<'PY'
import secrets
print(secrets.token_urlsafe(32))
PY
)"

NEW_TOKEN="$NEW_TOKEN" python3 - <<'PY'
import os
from pathlib import Path

path = Path(".runtime/worker.env")
new_token = os.environ["NEW_TOKEN"]
lines = path.read_text().splitlines()
out = []
seen = False
for line in lines:
    if line.startswith("PI_AGENT_WORKER_TOKEN="):
        out.append("PI_AGENT_WORKER_TOKEN=" + new_token)
        seen = True
    else:
        out.append(line)
if not seen:
    out.append("PI_AGENT_WORKER_TOKEN=" + new_token)
path.write_text("\n".join(out).rstrip() + "\n")
PY

chmod 600 .runtime/worker.env
systemctl --user restart pi-agent-worker
```

PC1 must use the same new token in `PI_AGENT_WORKER_TOKEN`. A stale or wrong
token should fail as `unauthorized`; a non-allowlisted caller should fail as
`client_not_allowed`.

## Find PC2 IP

Linux:

```bash
ip -4 addr
hostname -I
```

For a private overlay numeric-IP run, use the overlay IPv4 address if present. This is still treated as direct IP in this project because PC1 calls `http://<100.x.y.z>:9000` directly and does not rely on DNS, proxy, or public exposure tooling.

macOS:

```bash
ipconfig getifaddr en0
ipconfig getifaddr en1
```

Windows PowerShell:

```powershell
Get-NetIPAddress -AddressFamily IPv4 | Where-Object {$_.IPAddress -notlike '127.*'}
```

## Preflight

Optional loopback contract check:

```bash
PYTHONPATH=src python3 scripts/run_loopback_contract_check.py \
  --session-id local-check-001
```

Expected output includes:

```text
loopback_contract_check=ok
worker_health=ok
worker_analyze_data=ok
worker_finalize_report=ok
worker_llm_propose=waiting_for_llm
go_no_go_status=expected_not_ready
next_step=run_on_real_pc2_private_ip
```

This starts a loopback worker, uses the synthetic manifest/metrics/artifact in
`examples/`, writes public contract-check evidence, and confirms local loopback evidence
cannot pass the final direct-IP go/no-go gate. It is only a development check
for command order and data-analysis plumbing; it does not prove firewall,
non-loopback direct-IP, or real PC2 `llama.cpp` readiness.

Print a public-safe command sequence for the selected PC1/PC2 operating systems:

```bash
PYTHONPATH=src python3 scripts/print_two_machine_runbook.py \
  --pc1-platform Linux \
  --pc2-platform Linux \
  --session-id demo-session-001
```

The generated runbook uses placeholders for the worker token, PC1 private IP, PC2 private IP, and PC2-local paths. It does not read or echo `PI_AGENT_WORKER_TOKEN`, `PI_WORKER_URL`, local IPs, or registered paths from the environment, and the generated commands read the worker token from `PI_AGENT_WORKER_TOKEN` instead of putting it in `--token` command-line arguments.
It also prints an optional post-reboot smoke command that can be run after a
maintenance window to confirm remote UI preflight, direct worker data-analysis,
report finalization, and PC2-local LLM proposal recovery.

On PC2, print local IPv4 candidates:

```bash
PYTHONPATH=src python3 scripts/check_direct_ip.py --port 9000
```

On PC2, validate the planned worker inputs before binding the port:

```bash
export PI_AGENT_SESSION_ID="demo-$(date +%Y%m%d-%H%M%S)"
export PI_AGENT_WORKER_TOKEN='<random-session-token>'
export PI_DATASET_MANIFESTS='synthetic-demo=/absolute/path/on/pc2/manifest.csv'
export PI_METRICS_FILES='baseline-metrics=/absolute/path/on/pc2/metrics.json'
export PI_PUBLIC_ARTIFACTS='pub-report-abc123=/absolute/path/on/pc2/public_report.json'
PYTHONPATH=src python3 scripts/check_pc2_readiness.py \
  --host <pc2-private-ip> \
  --port 9000 \
  --allow-client <pc1-ip> \
  --session-id "$PI_AGENT_SESSION_ID" \
  --require-llm \
  --evidence-out runs/direct_ip_check/<pc2>_readiness.json
```

For release or reboot-recovery evidence, add `--require-git-source`. This
requires PC2 to run from a clean git checkout instead of an untraceable copied
folder.

Expected output for a fully prepared PC2 includes:

```text
source_git=present
source_dirty=false
worker_token=present
bind=direct_ip
allow_clients=present
dataset_manifests=ok
metrics_files=ok
public_artifacts=ok
llama_cpp=ok
pc2_readiness=ok
```

`PI_AGENT_SESSION_ID` is a public correlation id, not a worker token or secret. Use the same value for PC2 readiness and PC1 direct-IP check. Allowed session ids are 3-64 characters, start with a letter or digit, and then use only letters, digits, `.`, `_`, or `-`. Do not put tokens, patient identifiers, paths, URLs, or hostnames in this value. The readiness script does not print the worker token, registered local paths, raw manifest rows, planned bind host, session id, or the `llama.cpp` endpoint. If `llama.cpp` is not available and `--require-llm` is set, it returns `pc2_readiness=failed` and `error=llm_not_ready`. Its evidence JSON stores status enums, counts, token-HMAC `worker_identity`, and `session_id` so later validators can verify that PC2 readiness and PC1 direct-IP check refer to the same worker and same session without storing the raw PC2 IP, port, or worker URL.

Public artifact IDs must use the `pub-` prefix, such as `pub-report-abc123`; private-like IDs such as `private-artifact-123` are rejected before lookup or evidence writing.

Validate PC2-local readiness evidence before starting the worker:

```bash
PYTHONPATH=src python3 scripts/validate_pc2_readiness_evidence.py \
  runs/direct_ip_check/<pc2>_readiness.json \
  --require-direct-bind \
  --require-llm-ready
```

Strict source-traceable validation:

```bash
PYTHONPATH=src python3 scripts/validate_pc2_readiness_evidence.py \
  runs/direct_ip_check/<pc2>_readiness.json \
  --require-direct-bind \
  --require-llm-ready \
  --require-source-traceable
```

`evidence_status=not_direct_bind` means the PC2 preflight was run in loopback mode and cannot prove the planned split-PC bind. `evidence_status=missing_bind_host`, `evidence_status=missing_bind_port`, or `evidence_status=missing_worker_identity` means the evidence is stale, legacy, or incomplete and cannot be matched against PC1 direct-IP evidence. `evidence_status=missing_allow_clients` means direct-IP mode is not protected by a recorded PC1 allowlist and cannot be used for final go/no-go. `evidence_status=llm_not_ready` means `llama.cpp` is still missing or unreachable on PC2. `evidence_status=source_not_traceable` means PC2 was not running from a clean git checkout.

On PC1, after the PC2 worker exists:

```bash
PYTHONPATH=src python3 scripts/check_direct_ip.py --worker-url http://127.0.0.1:19000
```

`<pc2-ip>` must be an RFC1918 private LAN IP or a numeric private overlay IP in `100.64.0.0/10` for PC1/PC2 direct-IP runs. Public IPs, DNS hostnames, and URL userinfo are rejected before worker-token transmission or evidence writing. Use `127.0.0.1` only for loopback contract checks.

Full PC1-to-PC2 synthetic contract check:

```bash
PYTHONPATH=src python3 scripts/check_direct_ip.py \
  --worker-url http://127.0.0.1:19000 \
  --run-check \
  --manifest-id synthetic-demo \
  --artifact-id pub-report-abc123 \
  --session-id "$PI_AGENT_SESSION_ID" \
  --evidence-out runs/direct_ip_check/<pc1>_to_<pc2>.json
```

Expected output includes:

```text
worker_health=ok
worker_analyze_data=ok
worker_finalize_report=ok
worker_artifact=ok
public_payload_safe=True
```

Add local LLM readiness to the same public evidence file when PC2 is expected to have `llama.cpp` running:

```bash
PYTHONPATH=src python3 scripts/check_direct_ip.py \
  --worker-url http://127.0.0.1:19000 \
  --run-check \
  --check-llm \
  --manifest-id synthetic-demo \
  --artifact-id pub-report-abc123 \
  --session-id "$PI_AGENT_SESSION_ID" \
  --evidence-out runs/direct_ip_check/<pc1>_to_<pc2>_with_llm.json
```

Expected LLM-ready output includes:

```text
worker_llm_propose=ok
```

If `llama.cpp` is not reachable on PC2, the command still records the state without falling back to a fake response backend:

```text
worker_llm_propose=waiting_for_llm
```

Validate the evidence before using it as completion proof:

```bash
PYTHONPATH=src python3 scripts/validate_direct_ip_evidence.py \
  runs/direct_ip_check/<pc1>_to_<pc2>.json \
  --require-non-loopback
```

For a complete PC1/PC2 direct-IP run, require both non-loopback networking and local LLM readiness:

```bash
PYTHONPATH=src python3 scripts/validate_direct_ip_evidence.py \
  runs/direct_ip_check/<pc1>_to_<pc2>_with_llm.json \
  --require-non-loopback \
  --require-llm-ready
```

`evidence_status=llm_not_ready` means deterministic data analysis may still be working, but the PC2 local LLM portion is not ready enough to claim the full co-scientist setup.

Finally, validate the PC2-local readiness evidence and PC1-to-PC2 check evidence together:

```bash
PYTHONPATH=src python3 scripts/validate_deployment_evidence.py \
  --pc2-readiness runs/direct_ip_check/<pc2>_readiness.json \
  --direct-ip runs/direct_ip_check/<pc1>_to_<pc2>_with_llm.json
```

Use the strict source gate when the evidence must prove reproducibility across
restarts or another operator:

```bash
PYTHONPATH=src python3 scripts/validate_deployment_evidence.py \
  --pc2-readiness runs/direct_ip_check/<pc2>_readiness.json \
  --direct-ip runs/direct_ip_check/<pc1>_to_<pc2>_with_llm.json \
  --require-source-traceable
```

`deployment_evidence_status=ok` is the minimal completion proof for the PC1/PC2 infrastructure. It requires PC2 readiness evidence to pass `--require-direct-bind --require-llm-ready` with `allow_clients=present`, direct-IP evidence to pass `--require-non-loopback --require-llm-ready`, the two files to share the same token-HMAC `worker_identity`, the two files to share the same non-empty `session_id`, and both `generated_at_utc` timestamps to be within the 24-hour freshness window. If the two evidence files point at different workers or sessions, the validator returns `deployment_evidence_status=evidence_mismatch` without printing the raw IP, port, worker identity, or session id. If either file is too old or has a missing/invalid timestamp, it returns `deployment_evidence_status=evidence_stale` without printing the raw timestamp.

For non-ready bundle states, `validate_deployment_evidence.py` also prints a fixed public-safe `next_step=<code>` hint. This keeps the lower-level validator actionable when an operator runs it before the full go/no-go command. If either evidence file is invalid JSON, the bundle validator cannot safely identify which side is stale, so it prints both `next_step=run_pc2_readiness` and `next_step=run_direct_ip_check` without printing either local path.

For the final operator go/no-go gate, run:

```bash
PYTHONPATH=src python3 scripts/pi_agent_go_no_go.py \
  --pc2-readiness runs/direct_ip_check/<pc2>_readiness.json \
  --direct-ip runs/direct_ip_check/<pc1>_to_<pc2>_with_llm.json
```

Strict source-traceable go/no-go:

```bash
PYTHONPATH=src python3 scripts/pi_agent_go_no_go.py \
  --pc2-readiness runs/direct_ip_check/<pc2>_readiness.json \
  --direct-ip runs/direct_ip_check/<pc1>_to_<pc2>_with_llm.json \
  --require-source-traceable
```

Expected completion output:

```text
plan_consistency=ok
red_team_cases=loaded
red_team_coverage=loaded
pc2_readiness=ok
direct_ip=ok
deployment_evidence_status=ok
go_no_go_status=ready
```

If either evidence file is missing, invalid JSON, loopback-only, LLM-not-ready, stale, host-mismatched, session-mismatched, public/DNS worker-URL based, or contains an invalid session id, the go/no-go command returns non-zero and prints `go_no_go_status=missing_evidence`, `go_no_go_status=invalid_evidence`, or `go_no_go_status=not_ready:<reason>` without printing the raw host, session, path, or timestamp values. It also prints one or more fixed `next_step=<code>` hints so the operator knows which public-safe action to take next. The bundle validator prints the same codes for the non-ready states it can classify:

```text
run_pc2_readiness
run_direct_ip_check
rerun_pc2_readiness_with_direct_host
set_pc2_allow_client_and_rerun_readiness
start_pc2_llama_cpp_and_rerun_readiness
rerun_direct_ip_check_against_pc2_private_ip
start_pc2_llama_cpp_and_rerun_direct_ip_llm_check
rerun_both_evidence_with_same_session_host_port
rerun_both_evidence_with_fresh_session
```

If one evidence file is invalid JSON but the other can still be loaded, the go/no-go command still validates the loaded file and prints both public-safe problems. For example, a broken PC2 readiness JSON plus a direct-IP evidence file that points at a public/DNS worker URL will print both `pc2_readiness=invalid_json` and `direct_ip=worker_url_not_private`, with next steps for both sides.

If both PC2 readiness and PC1 direct-IP check report LLM-not-ready, the go/no-go command prints both LLM remediation hints: start or fix PC2 `llama.cpp`, rerun PC2 readiness, and rerun the PC1 direct-IP LLM evidence.

Loopback evidence is valid for local regression but should return `evidence_status=not_two_machine` when `--require-non-loopback` is used.

Expected healthy output:

```text
direct_ip_mode=enabled
worker_health=ok
```

Expected unavailable output:

```text
worker_health=unavailable
```

Unavailable means one of these is wrong:

- PC2 worker is not running.
- PC2 worker is bound only to `127.0.0.1`.
- PC2 firewall blocks the port.
- PC1 and PC2 are not on the same reachable network.
- The URL or token is wrong.

## Firewall

Linux example:

```bash
sudo ufw allow from <pc1-ip> to any port 9000 proto tcp
```

macOS: use System Settings -> Network -> Firewall, or keep the worker bound to a specific private interface during internal testing.

Windows PowerShell example:

```powershell
New-NetFirewallRule -DisplayName "PI Agent Worker" -Direction Inbound -Protocol TCP -LocalPort 9000 -RemoteAddress <pc1-ip> -Action Allow
```

## Security Defaults

- Require `PI_AGENT_WORKER_TOKEN` for all non-health APIs, including read endpoints and approval endpoints.
- Require `PI_ALLOWED_CLIENTS=<pc1-ip>` in direct-IP mode.
- Bind the worker to a specific PC2 private IP when possible. Avoid `0.0.0.0` as a default.
- Rotate session-scoped worker tokens for real-data runs. Do not use `change-me`.
- Keep `llama.cpp` on `127.0.0.1`.
- Reject non-loopback `LLAMA_CPP_BASE_URL`; v1 expects the LLM server on PC2 loopback.
- Do not send raw patient data, raw filenames, private paths, or row-level records to PC1.
- Do not use commercial LLM endpoints from PC2 for patient-adjacent data.
- Use small-cell suppression for every public surface: cards, events, reports, metric summaries, and chart labels. The planned default is to suppress or merge groups with `n < 5`.
- Do not expose totals or complements that allow suppressed groups to be reconstructed by subtraction.
- Keep private traces on PC2 and expose only public trace events to PC1.
- Serve artifacts by opaque IDs only. Do not accept user-provided relative paths or filenames. Registered artifact JSON must pass the public-release validator before it is returned.

Worker startup preflight fails before binding the port when operator input is unsafe:

```text
broad_bind_requires_explicit_override
missing_allow_client_for_direct_ip
registered_path_not_found
invalid_registry_id
public_artifact_failed_release_validation
```

Use `--allow-broad-bind` only after firewall review. The preferred configuration is still `--host <pc2-private-ip> --allow-client <pc1-ip>`.

## Data Analysis Boundary

PC2 can run data analysis, but only sanitized results should cross to PC1:

- dataset inventory: counts, modality, label distribution, split counts
- data quality: missing labels, corrupt files, duplicated image IDs, class imbalance
- leakage checks: patient-level split overlap, duplicate hashes across splits
- cohort analysis: aggregate group counts with small-cell suppression
- metric analysis: AUC/accuracy/sensitivity/specificity summaries by split
- error analysis: aggregate false-positive/false-negative counts, not raw images

The public output should be a `DataAnalysisCard`, not a raw DataFrame. The default `analyze_data` command runs a dataset preflight: inventory + required-field quality checks + split-leakage checks. If split leakage is detected, the card status is `blocked` and the PC1 goal stops with `blocked_reason="worker_step_blocked"`.

Current worker command example:

```bash
export PI_AGENT_WORKER_TOKEN='<random-session-token>'

curl -fsS -X POST "http://127.0.0.1:19000/api/worker/step" \
  -H "Authorization: Bearer ${PI_AGENT_WORKER_TOKEN}" \
  -H "Content-Type: application/json" \
  -d '{"command":"analyze_data","payload":{"manifest_id":"synthetic-demo"}}'
```

Additional deterministic data-analysis commands:

```bash
curl -fsS -X POST "http://127.0.0.1:19000/api/worker/step" \
  -H "Authorization: Bearer ${PI_AGENT_WORKER_TOKEN}" \
  -H "Content-Type: application/json" \
  -d '{"command":"check_split_leakage","payload":{"manifest_id":"synthetic-demo"}}'

curl -fsS -X POST "http://127.0.0.1:19000/api/worker/step" \
  -H "Authorization: Bearer ${PI_AGENT_WORKER_TOKEN}" \
  -H "Content-Type: application/json" \
  -d '{"command":"analyze_metrics","payload":{"metrics_id":"baseline-metrics"}}'

curl -fsS -X POST "http://127.0.0.1:19000/api/worker/step" \
  -H "Authorization: Bearer ${PI_AGENT_WORKER_TOKEN}" \
  -H "Content-Type: application/json" \
  -d '{"command":"analyze_errors","payload":{"false_positive_count":8,"false_negative_count":6}}'
```

Final public report assembly uses validated public cards only:

```bash
curl -fsS -X POST "http://127.0.0.1:19000/api/worker/step" \
  -H "Authorization: Bearer ${PI_AGENT_WORKER_TOKEN}" \
  -H "Content-Type: application/json" \
  -d '{"command":"finalize_report","payload":{"title":"Fundus preflight report","cards":[{"card_id":"dataset-preflight","title":"Dataset preflight","analysis_type":"dataset_preflight","status":"ok","summary":"Dataset preflight passed aggregate checks.","metrics":{"n_rows":10},"tables":[{"name":"split_counts","rows":[{"split":"suppressed","n":"suppressed"}]}],"caveats":["Small cells are suppressed before release."],"suppression_applied":true}]}}'
```

The response is a `PublicReportCard`. If a supplied public card contains patient IDs, raw image filenames, local paths, or private artifact IDs, the worker rejects the report as `public_payload_rejected` without echoing the sensitive value.

Public artifacts can be registered at worker startup:

```bash
export PI_DATASET_MANIFESTS='synthetic-demo=/absolute/path/on/pc2/manifest.csv'
export PI_METRICS_FILES='baseline-metrics=/absolute/path/on/pc2/metrics.json'
export PI_PUBLIC_ARTIFACTS='pub-report-abc123=/absolute/path/on/pc2/public_report.json'

PYTHONPATH=src python3 scripts/run_secure_worker.py \
  --host <pc2-private-ip> \
  --port 9000
```

For patient-adjacent operations, do not expose sensitive path names through
argv, shell history, screenshots, or support tickets. The CLI mapping is for the
synthetic example; wrap it with a PC2-local config/env-file registry before using
real project paths.

PC1 fetches by opaque ID only:

```bash
curl -fsS "http://127.0.0.1:19000/api/artifacts/pub-report-abc123" \
  -H "Authorization: Bearer ${PI_AGENT_WORKER_TOKEN}"
```

Invalid IDs such as `../private`, `/data/fundus/a.png`, `C:\data\fundus\a.png`, `image.jpg`, or `private-artifact-123` are rejected before lookup.

PC1 Python client example:

```python
import os

from pi_agent.remote.client import RemoteWorkerClient

client = RemoteWorkerClient("http://127.0.0.1:19000", token=os.environ["PI_AGENT_WORKER_TOKEN"])
result = client.run_step("analyze_data", {"manifest_id": "synthetic-demo"})
```

The client maps direct-IP failures into explicit public codes:

```text
timeout/unreachable -> worker_unavailable
401 -> worker_unauthorized
403 -> client_not_allowed
409 proposal_hash_mismatch -> proposal_hash_mismatch
```

The worker rejects `manifest_path` or `metrics_path` from the PC1 payload. PC2 resolves `manifest_id` and `metrics_id` through its local startup registry.
The client also rejects path-like artifact identifiers before issuing an artifact request.

## PC1 Web Goal Flow

Start the PC1 web UI with the worker location and shared worker token:

```bash
export PI_AGENT_WEB_TOKEN='<web-session-token>'
export PI_AGENT_WORKER_TOKEN='<worker-session-token>'
PYTHONPATH=src python3 scripts/run_remote_ui_demo.py \
  --worker-url 'http://127.0.0.1:19000' \
  --host 127.0.0.1 \
  --port 8765
```

In the browser:

```text
Create Goal -> Propose Step -> Approve -> Run Approved Step -> Finalize Report -> Refresh Events
```

The goal event stream records `step_started`, `step_result_card`, and, when PC2 blocks the analysis, `worker_step_blocked`.

If PC2 was unreachable and the goal is blocked with `worker_unavailable`, fix the PC2 worker or network setting and then use:

```text
Resume To Running -> Run Approved Step -> Refresh Events
```

The resume API is:

```text
POST /api/goals/<goal_id>/resume
```

Resume is allowed only for blocked goals, the reason must be public-safe, and resuming to `running` requires the same unconsumed approved step.

## Completion Evidence

Use `docs/pi_agent_acceptance_audit.md` as the source of truth for what must be proven before the PC1/PC2 architecture is called complete. A passing local source test suite is not enough by itself.
