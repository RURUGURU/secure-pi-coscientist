#!/usr/bin/env bash
set -euo pipefail

: "${PI_AGENT_REPO_DIR:?Set PI_AGENT_REPO_DIR in the PC2 env file.}"
: "${PI_AGENT_PYTHON:?Set PI_AGENT_PYTHON in the PC2 env file.}"
: "${PI_AGENT_PC2_BIND_HOST:?Set PI_AGENT_PC2_BIND_HOST in the PC2 env file.}"
: "${PI_AGENT_WORKER_TOKEN:?Set PI_AGENT_WORKER_TOKEN in the PC2 env file.}"
: "${PI_ALLOWED_CLIENTS:?Set PI_ALLOWED_CLIENTS in the PC2 env file.}"

PI_AGENT_WORKER_PORT="${PI_AGENT_WORKER_PORT:-9000}"
LLAMA_CPP_BASE_URL="${LLAMA_CPP_BASE_URL:-http://127.0.0.1:8080}"
LLAMA_CPP_MODEL="${LLAMA_CPP_MODEL:-qwen3.5-4b}"

export PI_AGENT_WORKER_TOKEN
export PI_ALLOWED_CLIENTS
export PI_DATASET_MANIFESTS="${PI_DATASET_MANIFESTS:-}"
export PI_METRICS_FILES="${PI_METRICS_FILES:-}"
export PI_PUBLIC_ARTIFACTS="${PI_PUBLIC_ARTIFACTS:-}"
export LLAMA_CPP_BASE_URL
export LLAMA_CPP_MODEL
export PYTHONPATH="${PI_AGENT_REPO_DIR}/src${PYTHONPATH:+:${PYTHONPATH}}"

cd "$PI_AGENT_REPO_DIR"

# Registry paths are read from the env file, not passed as command-line
# arguments. This keeps private PC2 file paths out of long-running process argv.
exec "$PI_AGENT_PYTHON" scripts/run_secure_worker.py \
  --host "$PI_AGENT_PC2_BIND_HOST" \
  --port "$PI_AGENT_WORKER_PORT"

