#!/usr/bin/env bash
set -euo pipefail

ENV_FILE="${1:-${PI_AGENT_PC2_ENV_FILE:-/etc/secure-pi-coscientist/pc2-worker.env}}"
SESSION="${PI_AGENT_TMUX_SESSION:-pi-agent-worker}"

if ! command -v tmux >/dev/null 2>&1; then
  echo "error=tmux_not_found" >&2
  echo "install tmux or use systemd with deploy/pc2/pi-agent-worker.service" >&2
  exit 127
fi

if [[ ! -r "$ENV_FILE" ]]; then
  echo "error=env_file_not_readable path=$ENV_FILE" >&2
  exit 2
fi

if tmux has-session -t "$SESSION" 2>/dev/null; then
  echo "error=session_already_running session=$SESSION" >&2
  echo "stop it with: tmux kill-session -t $SESSION" >&2
  exit 3
fi

QUOTED_ENV_FILE="$(printf '%q' "$ENV_FILE")"

# [SECURITY][Risk:Major][Scope:process_argv]
# The worker token and private registry paths are loaded inside tmux from the
# env file. They are not passed as command-line flags, so `ps` should show only
# host/port for the Python worker process.
tmux new-session -d -s "$SESSION" \
  "set -a; . $QUOTED_ENV_FILE; set +a; exec \"\$PI_AGENT_REPO_DIR/deploy/pc2/run-worker-from-env.sh\""

echo "worker_tmux=started"
echo "session=$SESSION"
echo "env_file=$ENV_FILE"
