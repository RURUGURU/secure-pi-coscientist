# PI Agent Co-Scientist Threat Model

This threat model is scoped to the planned PC1/PC2 direct-IP PI Agent co-scientist.

## Assets

- Patient data and raw fundus images on PC2.
- Dataset manifests, split files, labels, image hashes, metrics, and private artifacts on PC2.
- Local `llama.cpp` prompts and responses on PC2.
- Private trace logs and private worker results on PC2.
- Public cards, public events, public reports, and opaque public artifact refs exposed to PC1.
- Worker tokens and allowlist configuration.
- Human approvals for experiment steps.

## Trust Boundaries

```text
PC1 operator UI / reviewer
  -> direct private IP
  -> PC2 secure worker
  -> local private data and local llama.cpp
```

Main boundaries:

- PC1 to PC2 worker API.
- PC2 worker to local `llama.cpp`.
- PC2 private storage to PC2 public-release storage.
- Addon private result to public card/event/report.
- Human approval to runner execution.

## Attacker-Controlled Inputs

- PC1 user prompts and messages.
- Direct-IP HTTP requests to PC2 worker.
- Goal IDs, trace IDs, artifact IDs, cursors, and approval payloads.
- Dataset manifests in synthetic or test mode.
- LLM outputs from local `llama.cpp`.
- Addon outputs before release validation.
- Environment variables such as `LLAMA_CPP_BASE_URL`, `PI_AGENT_WORKER_TOKEN`, and `PI_ALLOWED_CLIENTS`.

## Required Invariants

- Raw patient data never leaves PC2.
- PC2 `llama.cpp` endpoint stays loopback-only.
- Non-loopback LLM endpoints are rejected unless a reviewed egress override is explicitly enabled.
- Public responses contain no patient IDs, MRNs, accessions, absolute paths, raw filenames, row-level records, or private artifact IDs.
- Every public artifact ref is opaque and server-resolved.
- `goal_id`, `trace_id`, and artifact IDs are validated before filesystem lookup.
- Every mutating or experiment-running action requires exact `step_id + proposal_hash` approval.
- Approval is one-time and replay-protected.
- Small groups are suppressed or merged across every public surface.
- Suppressed groups cannot be reconstructed by complement/differencing.
- LLM-backed proposals require an evidence bundle.
- Deterministic data-analysis commands continue without LLM.

## High-Risk Failure Modes

| Failure mode | Impact | Required control |
| --- | --- | --- |
| PC2 returns raw path or patient ID in a public card | PHI/privacy leak | Public-release validator, nested payload scan, red-team tests |
| Artifact endpoint accepts `../` path | Private trace/artifact disclosure | Opaque IDs, regex validation, root containment checks |
| Approval replay triggers duplicate run | Uncontrolled experiment execution | One-time `proposal_hash`, idempotency key, consumed-state test |
| Same LAN attacker calls worker | Unauthorized execution or data probing | Token auth, `PI_ALLOWED_CLIENTS`, firewall, optional TLS/tunnel |
| Worker binds to every interface by accident | Wider network exposure than intended | Startup preflight rejects `0.0.0.0`/`::` unless explicitly overridden |
| LLM endpoint points to remote host | Prompt/data egress | Loopback-only `LLAMA_CPP_BASE_URL` guard |
| LLM hallucinates unsupported step | Bad experiment or misleading report | Evidence bundle requirement, critic review, human approval |
| Small-cell aggregate leaks rare subgroup | Re-identification risk | Suppression/merge and complement protection |
| Worker crashes mid-run | Duplicated execution or lost state | Durable goal state, cursor replay, idempotency |
| Old fake-response path reappears in public API | Demo works without real local LLM | Plan consistency checker and no public fake-response backend gate |

## Go / No-Go Gates

### Synthetic Local Demo

Go if:

- Existing local demo tests pass.
- `llama.cpp` unavailable is reported clearly.
- No patient data is used.

No-go if:

- Public traces include local absolute paths.
- Public fake-response backend is exposed via CLI/API.

### Single-Machine Worker Smoke

Go if:

- Worker health returns ok.
- Token-protected step API rejects missing/wrong token.
- Deterministic data analysis returns a validated public card.
- Red-team privacy/path cases fail closed.

No-go if:

- Any public response exposes a private path, patient ID, or raw filename.
- `run_approved_step` can run without approval.

### Two-Machine Direct-IP Demo

Go if:

- PC1 reaches PC2 `/api/health`.
- Authenticated PC1 can run a deterministic analysis command.
- Non-allowlisted client is rejected.
- Wrong token is rejected.
- Startup preflight rejects missing PC1 allowlist, broad bind without explicit override, missing registered files, and unsafe public artifacts.
- Local `llama.cpp` remains loopback-only on PC2.
- PC1 sees only public cards/events/artifact refs.

No-go if:

- Worker is bound broadly without firewall/allowlist.
- Plain HTTP is used with real patient-adjacent data.
- PC1 can request private artifact paths directly.

### Real Patient-Adjacent Trial

Go only if:

- TLS/mTLS or SSH tunnel is used over direct IP.
- All red-team cases have direct passing evidence.
- Small-cell suppression and complement protection are tested.
- Audit matrix has no `Planned` items for active scope.

No-go if:

- Any external/commercial LLM receives patient-adjacent payload.
- Any release validator failure is bypassed manually.
- Human approval can be replayed.

## Review Cadence

Update this threat model when:

- A new addon reads private data.
- A new public output type is added.
- A new worker endpoint is added.
- A new LLM backend or egress path is added.
- The deployment mode changes from synthetic demo to patient-adjacent work.
