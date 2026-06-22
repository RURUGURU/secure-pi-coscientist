# Security Policy

## Scope

This repository is a synthetic research demo. It is not approved for real PHI,
clinical use, or public internet exposure.

Security controls in scope:

- PC2 worker token authentication,
- PC1 IP allowlist,
- private numeric-IP worker URL validation,
- loopback-only local `llama.cpp` by default,
- public release validation,
- small-cell suppression,
- opaque public artifact IDs,
- durable human approval gates.

Security controls out of scope:

- hospital identity management,
- TLS/mTLS certificate lifecycle,
- production audit logging,
- endpoint detection and response,
- clinical validation,
- medical-device compliance.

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
- `LLAMA_CPP_BASE_URL` stays on `127.0.0.1` or `localhost` unless a separate
  egress review approves otherwise.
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
