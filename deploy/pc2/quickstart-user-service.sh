#!/usr/bin/env bash
set -euo pipefail

usage() {
  cat <<'EOF'
Usage:
  deploy/pc2/quickstart-user-service.sh --bind-host <pc2-private-ip> --allowed-client <pc1-private-ip> [--python-path /usr/bin/python3] [--start]

What it does:
  1. Creates .runtime/worker.env with a generated worker token.
  2. Registers included synthetic/RetinaMNIST example manifests.
  3. Writes ~/.config/systemd/user/pi-agent-worker.service.
  4. Optionally starts the user service when --start is passed.

The generated token is written only to .runtime/worker.env and is not printed.
EOF
}

repo_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
bind_host=""
allowed_client=""
runtime_dir=""
user_systemd_dir=""
python_path=""
start_service=0
dry_run_systemctl=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    --repo-dir)
      repo_dir="$2"
      shift 2
      ;;
    --bind-host)
      bind_host="$2"
      shift 2
      ;;
    --allowed-client)
      allowed_client="$2"
      shift 2
      ;;
    --runtime-dir)
      runtime_dir="$2"
      shift 2
      ;;
    --user-systemd-dir)
      user_systemd_dir="$2"
      shift 2
      ;;
    --python-path)
      python_path="$2"
      shift 2
      ;;
    --start)
      start_service=1
      shift
      ;;
    --dry-run-systemctl)
      dry_run_systemctl=1
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "error=unknown_argument arg=$1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

if [[ -z "$bind_host" || -z "$allowed_client" ]]; then
  echo "error=missing_required_ip" >&2
  usage >&2
  exit 2
fi

args=(
  scripts/prepare_pc2_runtime.py
  --repo-dir "$repo_dir"
  --bind-host "$bind_host"
  --allowed-client "$allowed_client"
  --generate-token
  --with-example-registry
)

if [[ -n "$runtime_dir" ]]; then
  args+=(--runtime-dir "$runtime_dir")
fi

if [[ -n "$user_systemd_dir" ]]; then
  args+=(--user-systemd-dir "$user_systemd_dir")
fi

if [[ -n "$python_path" ]]; then
  args+=(--python-path "$python_path")
fi

if [[ "$start_service" == "1" ]]; then
  args+=(--start-user-service)
else
  args+=(--enable-user-service)
fi

if [[ "$dry_run_systemctl" == "1" ]]; then
  args+=(--dry-run-systemctl)
fi

cd "$repo_dir"
PYTHONPATH=src "${PI_AGENT_PYTHON:-python3}" "${args[@]}"
