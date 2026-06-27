# Security Policy

## Scope

This repository is a synthetic research demo. It is not approved for real PHI,
clinical use, or public internet exposure.

Security controls in scope:

- PC2 worker token authentication (constant-time comparison),
- PC1 IP allowlist (including the worker health endpoint),
- private numeric-IP worker URL validation,
- loopback-only local `llama.cpp` by default,
- PC1 ingress validation of every worker response (single chokepoint),
- public release validation (fail-closed counts, complement-differencing guard,
  ASCII keys, NFKC normalization, bounded recursion/length),
- browser hardening: JSON-only request bodies (CSRF defense) and security
  response headers (CSP, X-Frame-Options, X-Content-Type-Options, Referrer),
- optional per-IP auth rate-limit / lockout on the web and worker token
  endpoints (brute-force throttle),
- small-cell suppression,
- opaque public artifact IDs,
- durable human approval gates with atomic goal-store persistence and a
  reentrant in-process + advisory-`flock` lock,
- optional TLS/mTLS transport and an optional operational audit log (see below).

Security controls out of scope (operational / institutional):

- hospital identity management and per-user RBAC,
- TLS/mTLS certificate issuance and lifecycle (the transport hooks are provided),
- audit log retention / SIEM integration (the local sink is provided),
- secret-manager integration,
- endpoint detection and response,
- clinical validation,
- medical-device compliance.

## Optional production controls (opt-in via environment)

These default to off so the synthetic demo and tests are unchanged; enable them
for patient-adjacent deployments.

- **TLS / mTLS** — set `PI_AGENT_WEB_TLS_CERT` + `PI_AGENT_WEB_TLS_KEY` (PC1) and
  `PI_AGENT_WORKER_TLS_CERT` + `PI_AGENT_WORKER_TLS_KEY` (PC2) to serve HTTPS
  directly (TLS 1.2+). Add `*_TLS_CLIENT_CA` to require and verify client
  certificates (mutual TLS).
- **Audit log** — set `PI_AGENT_AUDIT_LOG=/path/to/audit.jsonl` to record
  goal creation, approvals, step execution, worker dispatch outcomes, and
  auth/release denials (with client IP). The log is private and PHI-safe by
  construction (operational fields only); keep its file mode restricted.
- **Approval execution TTL** — set `PI_AGENT_APPROVAL_EXEC_TTL_SECONDS=<n>` to
  reject an approved step that is executed more than `n` seconds after approval
  (default unset = no execution expiry, preserving retry-after-resume).
- **Model integrity** — pin the GGUF checksum in `LLAMA_CPP_GGUF_SHA256` and run
  `python3 scripts/verify_model_integrity.py` before serving; it fails on a
  checksum mismatch and warns when the model is not pinned.
- **Image digest pin** — `python3 scripts/pin_image_digest.py` resolves the GPU
  image's immutable digest and (with `--write-env <file>`) pins
  `LLAMA_CPP_IMAGE` to `repo@sha256:...`; `--verify` confirms a configured pin
  still matches the local image.
- **Auth rate-limit / lockout** — set `PI_AGENT_AUTH_MAX_FAILURES=<n>` (an
  integer; with optional `PI_AGENT_AUTH_LOCKOUT_SECONDS`, default 300, and
  `PI_AGENT_AUTH_FAILURE_WINDOW_SECONDS`, default 60) to lock a client IP out of
  the token-protected routes after `n` failures in the window (brute-force
  throttle; default unset = disabled). It applies to every authenticated route
  (not a dedicated endpoint): during lockout the web server returns 401 (every
  attempt fails) and the worker returns 429. The client IP comes from the socket
  only (no `X-Forwarded-For` trust); the counters are in-memory per process, so
  behind multiple worker processes or a load balancer, enforce the limit at the
  proxy/ingress layer as well.

## Reporting

For private deployments, report issues through the deployment owner. Do not
open public issues containing:

- worker tokens,
- real patient identifiers,
- real endpoint details,
- raw manifests,
- screenshots of private paths,
- generated direct-IP evidence files.

## Deployment Assumptions

- PC2 holds private data and local model execution.
- PC1 receives public-safe outputs only.
- `LLAMA_CPP_BASE_URL` stays on `127.0.0.1` or `localhost`; v1 does not support
  remote LLM egress.
- Worker URLs are base URLs with private numeric IPs only.
- Plain HTTP is limited to synthetic demos or isolated lab networks.

## Before Patient-Adjacent Use

Do all of the following:

1. Add TLS/mTLS or an SSH tunnel over the direct IP.
2. Run the red-team cases in the target environment.
3. Review small-cell suppression and complement-protection behavior.
4. Confirm logs and artifacts do not contain PHI.
5. Confirm no commercial or external LLM endpoint receives patient-adjacent
   prompts.
6. Complete local governance and security review.

Until those steps are complete, treat this repository as a synthetic demo only.
