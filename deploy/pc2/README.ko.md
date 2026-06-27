# PC2 GPU worker 배포 템플릿

이 폴더는 리눅스 PC2에서 Secure PI Co-Scientist를 반복 실행하기 위한 최소
배포 템플릿입니다.

구성은 둘로 나눕니다.

```text
docker compose -> PC2-local llama.cpp GPU server, 127.0.0.1:8080
systemd        -> PC2 secure worker, <pc2-private-ip>:9000
```

React Web UI는 PC1에서 실행합니다. PC2는 private registry, local LLM, data
analysis, Sentinel/public release gate만 맡습니다.

## 1. PC2 repo와 venv 준비

```bash
sudo mkdir -p /opt
sudo chown "$USER":"$USER" /opt
git clone https://github.com/RURUGURU/secure-pi-coscientist.git /opt/secure-pi-coscientist
cd /opt/secure-pi-coscientist

python3 -m venv .venv
. .venv/bin/activate
python -m pip install -U pip
python -m pip install -e .
```

## 2. env-file 작성

가장 짧은 user-service 준비 명령은 아래입니다. token은 `.runtime/worker.env`에만
기록되고 stdout에는 출력되지 않습니다.

```bash
deploy/pc2/quickstart-user-service.sh \
  --bind-host "<pc2-private-ip>" \
  --allowed-client "<pc1-private-ip>" \
  --python-path "$(command -v python3)"
nano .runtime/worker.env
systemctl --user daemon-reload
systemctl --user enable --now pi-agent-worker.service
```

명령이 실제로 어떤 systemd 동작을 할지 먼저 보려면:

```bash
deploy/pc2/quickstart-user-service.sh \
  --bind-host "<pc2-private-ip>" \
  --allowed-client "<pc1-private-ip>" \
  --python-path "$(command -v python3)" \
  --dry-run-systemctl
```

sudo 없이 user systemd 경로를 먼저 준비하려면 아래 명령을 사용할 수 있습니다.
이 명령은 `.runtime/worker.env`와 `~/.config/systemd/user/pi-agent-worker.service`
를 만들고, 실제 secret 값은 사용자가 직접 편집하게 둡니다.

```bash
PYTHONPATH=src python3 scripts/prepare_pc2_runtime.py \
  --repo-dir "$PWD" \
  --bind-host "<pc2-private-ip>" \
  --allowed-client "<pc1-private-ip>" \
  --python-path "$(command -v python3)" \
  --generate-token \
  --with-example-registry
nano .runtime/worker.env
systemctl --user daemon-reload
systemctl --user enable --now pi-agent-worker.service
```

`--python-path`는 worker service가 사용할 Python입니다. PC2에 `.venv`가 없거나
`python3-venv`가 설치되지 않은 서버에서는 `$(command -v python3)`처럼 현재
system Python을 명시하는 것이 가장 단순합니다. `--generate-token`은 token을
`.runtime/worker.env`에만 기록하고 stdout에는 출력하지 않습니다.
`--with-example-registry`는 포함된 synthetic/RetinaMNIST 예시 파일을 registry에
등록해 처음 실행할 때 바로 Web UI 흐름을 확인할 수 있게 합니다.
`--enable-user-service --dry-run-systemctl` 또는
`--start-user-service --dry-run-systemctl`로 실제 systemd 명령 실행 전 어떤
명령이 나갈지 먼저 확인할 수 있습니다.

system-wide systemd로 고정하려면 아래 `/etc/secure-pi-coscientist` 경로를 사용합니다.

```bash
sudo mkdir -p /etc/secure-pi-coscientist
sudo cp deploy/pc2/.env.example /etc/secure-pi-coscientist/pc2-worker.env
sudo chmod 600 /etc/secure-pi-coscientist/pc2-worker.env
sudo nano /etc/secure-pi-coscientist/pc2-worker.env
```

반드시 바꿀 값:

```text
PI_AGENT_PC2_BIND_HOST=<pc2-private-ip>
PI_ALLOWED_CLIENTS=<pc1-private-ip>
PI_AGENT_WORKER_TOKEN=<random-session-token>
HF_CACHE_DIR=<pc2-huggingface-cache-dir>
```

registry는 env-file에 둡니다.

```text
PI_DATASET_MANIFESTS=synthetic-demo=/path/on/pc2/manifest.csv
PI_METRICS_FILES=baseline-metrics=/path/on/pc2/metrics.json
PI_PUBLIC_ARTIFACTS=pub-report-abc123=/path/on/pc2/public_report.json
```

여러 mapping은 세미콜론으로 구분합니다.

```text
PI_DATASET_MANIFESTS='synthetic-demo=/data/a.csv;holdout-demo=/data/b.csv'
```

세미콜론이 들어간 값은 따옴표로 감싸야 합니다. 그래야 `systemd
EnvironmentFile`과 `set -a; . .runtime/worker.env` 방식의 readiness script가
같은 env-file을 읽을 수 있습니다.

공개 RetinaMNIST smoke manifest를 추가하려면:

```bash
cd ~/secure-pi-coscientist
PYTHONPATH=src python3 scripts/download_retinamnist_sample.py --max-per-split 25

# 예시: 기존 synthetic-demo mapping 뒤에 추가
PI_DATASET_MANIFESTS='synthetic-demo=/home/<user>/secure-pi-coscientist/examples/synthetic_fundus_manifest.csv;retinamnist-public=/home/<user>/secure-pi-coscientist/examples/public_retinamnist_manifest.csv'
```

## 3. llama.cpp GPU server 실행

```bash
cd /opt/secure-pi-coscientist
mkdir -p "$(grep '^HF_CACHE_DIR=' /etc/secure-pi-coscientist/pc2-worker.env | cut -d= -f2-)"
docker compose --env-file /etc/secure-pi-coscientist/pc2-worker.env \
  -f deploy/pc2/docker-compose.gpu.yml up -d

docker compose --env-file /etc/secure-pi-coscientist/pc2-worker.env \
  -f deploy/pc2/docker-compose.gpu.yml ps
curl -fsS http://127.0.0.1:8080/health
nvidia-smi
```

`llama.cpp`는 PC2 loopback에만 둡니다. PC1이 직접 `127.0.0.1:8080` 또는
PC2의 `8080`으로 접근하는 구조가 아닙니다.

재시작 복구 확인:

```bash
docker compose --env-file /etc/secure-pi-coscientist/pc2-worker.env \
  -f deploy/pc2/docker-compose.gpu.yml restart llama-cpp-gpu
curl -fsS http://127.0.0.1:8080/health
```

user systemd를 쓰는 경우에는 로그아웃/재부팅 뒤 복구를 위해 linger 상태를
확인합니다.

```bash
loginctl show-user "$USER" -p Linger
loginctl enable-linger "$USER"
```

`enable-linger` 권한이 없으면 관리자에게 요청합니다.

### 공급망 고정 (supply chain pinning)

GPU 이미지는 코드를 실행하고, GGUF는 신뢰 추론 코어입니다. 가변 태그
(`:server-cuda`)나 repo ref는 업스트림에서 백도어 빌드로 바뀔 수 있고, 그러면
다음 배포에서 조용히 로드됩니다. production에서는 아래를 고정합니다.

1. 이미지를 **immutable digest**로 고정합니다.

   ```bash
   docker buildx imagetools inspect ghcr.io/ggml-org/llama.cpp:server-cuda
   # 신뢰하는 digest를 env-file에 고정
   # LLAMA_CPP_IMAGE=ghcr.io/ggml-org/llama.cpp:server-cuda@sha256:<digest>
   ```

2. 다운로드된 GGUF의 **SHA256**을 확인하고 `LLAMA_CPP_GGUF_SHA256`에 기록한 뒤,
   serve 전에 검증 스크립트로 자동 확인합니다.

   ```bash
   # 기대 해시를 env에 기록한 상태에서:
   PYTHONPATH=src python3 scripts/verify_model_integrity.py
   # 정상: model_integrity=ok / 불일치: model_integrity=mismatch(비정상 종료)
   # 미설정 시 model_integrity=not_pinned 으로 현재 해시를 출력만 합니다.
   ```

`docker-compose.gpu.yml`은 `pull_policy: missing`과 `no-new-privileges`를
적용합니다. 따라서 이미지가 이미 로컬에 있으면 이동된 태그가 자동으로 다시
pull되지 않고, 컨테이너는 추가 권한을 얻지 못합니다. 추가로 cap drop이나
read-only rootfs가 필요하면 사용 중인 GPU 런타임에서 검증한 뒤 적용합니다.

## 4. PC2 readiness 확인

```bash
cd /opt/secure-pi-coscientist
set -a
. /etc/secure-pi-coscientist/pc2-worker.env
set +a

PYTHONPATH=src .venv/bin/python scripts/check_pc2_readiness.py \
  --host "$PI_AGENT_PC2_BIND_HOST" \
  --port "$PI_AGENT_WORKER_PORT" \
  --require-llm \
  --session-id demo-session-001 \
  --evidence-out runs/direct_ip_check/pc2_readiness.json
```

최종 발표/재부팅 복구 검증처럼 같은 코드를 내일도 반복해야 하는 경우에는
PC2 source가 clean git checkout인지도 같이 확인합니다.

```bash
PYTHONPATH=src .venv/bin/python scripts/check_pc2_readiness.py \
  --host "$PI_AGENT_PC2_BIND_HOST" \
  --port "$PI_AGENT_WORKER_PORT" \
  --require-llm \
  --require-git-source \
  --session-id demo-session-001 \
  --evidence-out runs/direct_ip_check/pc2_readiness.json
```

`source_git=missing` 또는 `source_dirty=true`이면 smoke 자체는 가능하더라도
어떤 commit으로 실행했는지 추적할 수 없습니다. 이때는 PC2를 GitHub private
repo에서 clone/pull한 clean checkout으로 맞춘 뒤 readiness를 다시 실행합니다.

정상 핵심 출력:

```text
source_git=present
source_revision=<commit>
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

## 5. sudo 없이 secure worker 빠른 검증

systemd로 고정하기 전에, 같은 env-file로 `tmux`에서 먼저 검증할 수 있습니다.
원격 서버에서 root 권한을 바로 쓰기 어렵거나, GPU/LLM/worker 연결을 빠르게
확인할 때 이 경로를 먼저 사용합니다.

```bash
cd /opt/secure-pi-coscientist
deploy/pc2/run-worker-tmux.sh /etc/secure-pi-coscientist/pc2-worker.env
tmux ls

set -a
. /etc/secure-pi-coscientist/pc2-worker.env
set +a
curl -fsS "http://${PI_AGENT_PC2_BIND_HOST}:${PI_AGENT_WORKER_PORT}/api/health"
```

중지:

```bash
tmux kill-session -t pi-agent-worker
```

이 방식도 token과 private registry path를 command-line flag로 넘기지 않습니다.
`ps`에는 Python worker의 host/port만 보이고, secret은 env-file에서만 읽습니다.

## 6. sudo 없이 secure worker를 user systemd로 고정

root 권한이 없거나, 발표/테스트용 Linux 서버에서 현재 사용자 계정으로 worker를
계속 띄우려면 user systemd unit을 씁니다.

```bash
cd ~/secure-pi-coscientist

# .runtime/worker.env는 deploy/pc2/.env.example을 복사해서 만든 private env-file입니다.
# token과 registry path가 들어가므로 Git에 커밋하지 않습니다.
mkdir -p .runtime ~/.config/systemd/user
cp deploy/pc2/pi-agent-worker.user.service ~/.config/systemd/user/pi-agent-worker.service

systemctl --user daemon-reload
systemctl --user enable --now pi-agent-worker
systemctl --user status pi-agent-worker --no-pager
```

중지/재시작:

```bash
systemctl --user restart pi-agent-worker
systemctl --user stop pi-agent-worker
```

worker health:

```bash
set -a
. ~/secure-pi-coscientist/.runtime/worker.env
set +a
curl -fsS "http://${PI_AGENT_PC2_BIND_HOST}:${PI_AGENT_WORKER_PORT}/api/health"
```

주의할 점:

- `loginctl show-user "$USER" -p Linger`가 `no`이면 로그아웃/재부팅 뒤 user
  service가 자동으로 살아나지 않을 수 있습니다.
- 장시간 운영하려면 관리자에게 아래 명령을 요청합니다.

```bash
sudo loginctl enable-linger "$USER"
```

## 7. root 권한이 있는 서버에서 secure worker systemd 등록

```bash
sudo useradd --system --home /opt/secure-pi-coscientist --shell /usr/sbin/nologin pi-agent || true
sudo chown -R pi-agent:pi-agent /opt/secure-pi-coscientist
sudo cp /opt/secure-pi-coscientist/deploy/pc2/pi-agent-worker.service /etc/systemd/system/pi-agent-worker.service

sudo systemctl daemon-reload
sudo systemctl enable --now pi-agent-worker
sudo systemctl status pi-agent-worker --no-pager
```

worker health:

```bash
curl -fsS "http://${PI_AGENT_PC2_BIND_HOST}:${PI_AGENT_WORKER_PORT}/api/health"
```

## 8. PC1에서 붙기

PC1에서:

```bash
ssh -N -L 127.0.0.1:19000:<pc2-private-ip>:9000 <pc2-user>@<pc2-private-ip>

export PI_WORKER_URL='http://127.0.0.1:19000'
export PI_AGENT_WORKER_TOKEN='<same-random-session-token>'
export PI_WORKER_TIMEOUT_SECONDS=60

umask 077
cat > pc1-connection.env <<'EOF'
PI_WORKER_URL=http://127.0.0.1:19000
PI_AGENT_WORKER_TOKEN=<same-random-session-token>
PI_WORKER_TIMEOUT_SECONDS=60
EOF

PYTHONPATH=src python3 scripts/check_direct_ip.py \
  --worker-url "$PI_WORKER_URL" \
  --run-check \
  --full-analysis \
  --check-llm \
  --manifest-id retinamnist-public \
  --metrics-id baseline-metrics \
  --artifact-id pub-report-abc123 \
  --session-id demo-session-001 \
  --evidence-out runs/direct_ip_check/pc1_to_pc2_with_llm.json

PYTHONPATH=src python3 scripts/run_remote_ui_demo.py \
  --connection-env-file ./pc1-connection.env \
  --host 127.0.0.1 \
  --port 8765
```

브라우저에서 `http://127.0.0.1:8765`를 열고:

```text
Start Goal Session
-> Approval Queue에서 Approve proposal
-> Run approved step
-> 다음 proposal은 Send to PI 또는 Auto Continue
-> Local GPU LLM proposal 확인
-> Final Report 확인
```

## 9. 중지/재시작

```bash
sudo systemctl restart pi-agent-worker
sudo systemctl stop pi-agent-worker

docker compose --env-file /etc/secure-pi-coscientist/pc2-worker.env \
  -f /opt/secure-pi-coscientist/deploy/pc2/docker-compose.gpu.yml restart
docker compose --env-file /etc/secure-pi-coscientist/pc2-worker.env \
  -f /opt/secure-pi-coscientist/deploy/pc2/docker-compose.gpu.yml down
```

## 10. 재부팅 복구 전제조건 확인

실제 서버를 재부팅하기 전에 worker user service, user linger, GPU LLM container
restart policy를 한 번에 확인합니다. 이 스크립트는 token, private registry path,
로그인 사용자명을 출력하지 않습니다.

```bash
cd ~/secure-pi-coscientist

PYTHONPATH=src python3 scripts/check_pc2_reboot_recovery.py \
  --session-id pc2-reboot-check \
  --evidence-out runs/direct_ip_check/pc2_reboot_readiness.json
```

정상 핵심 출력:

```text
user_linger=yes
worker_service_enabled=enabled
worker_service_active=active
llama_container_restart=unless-stopped
llama_container_state=running
llama_container_health=healthy
active_login_sessions_count=1
current_user_login_sessions_count=1
other_user_login_sessions_count=0
tmux_login_sessions_count=0
extra_login_sessions_present=false
reboot_safety=ready
pc2_reboot_recovery=ok
```

재부팅 직전에는 다른 작업 중인 사용자를 방해하지 않도록 active login gate를 켭니다.

```bash
PYTHONPATH=src python3 scripts/check_pc2_reboot_recovery.py \
  --session-id pc2-reboot-check \
  --fail-on-active-logins
```

`pc2_reboot_recovery=ok`는 자동복구 전제조건이 맞다는 뜻입니다. 실제 재부팅은
`reboot_safety=ready`일 때만 진행합니다. `reboot_safety=not_ready` 또는
`extra_login_sessions_present=true`는 자동복구 문제가 아니라 운영 안전 gate입니다.
`other_user_login_sessions_count`나 `tmux_login_sessions_count`가 0보다 크면 다른
작업자를 끊을 수 있으므로, 해당 세션이 정리된 뒤 재부팅을 진행합니다.

재부팅 또는 maintenance window가 끝난 뒤 PC1에서는 아래 명령으로 worker/UI/LLM
복구를 한 번에 확인합니다.

```bash
PYTHONPATH=src python3 scripts/run_post_reboot_worker_smoke.py \
  --connection-env-file ./pc1-connection.env \
  --session-id post-reboot-smoke
```

PC1에 `PI_AGENT_WORKER_TOKEN`이 이미 설정되어 있으면 env-file 없이
SSH tunnel의 `--worker-url http://127.0.0.1:19000` 또는 HTTPS endpoint로도
실행할 수 있습니다. raw direct HTTP 숫자 IP는 검토 후 `--allow-insecure-http`를
붙인 경우에만 사용합니다.

정상 핵심 출력:

```text
remote_ui_demo_check=ok
worker_health=ok
worker_finalize_report=ok
worker_llm_propose=ok
post_reboot_worker_smoke=ok
```

`worker_llm_propose=waiting_for_llm`이면 worker와 data-analysis contract는
살아있지만 PC2-local `llama.cpp`가 아직 준비되지 않은 상태입니다. 먼저
`docker ps`, `curl http://127.0.0.1:8080/health`, `nvidia-smi`를 확인합니다.

## 11. worker token 회전

demo 공유 전후에는 `PI_AGENT_WORKER_TOKEN`을 회전합니다. token 값은 shell
history나 문서에 남기지 않습니다.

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

PC1도 같은 새 token으로 `PI_AGENT_WORKER_TOKEN`을 갱신해야 합니다.

## 주의

- 이 템플릿은 리눅스 PC2 기준입니다.
- 실제 patient data 경로와 token은 Git에 커밋하지 않습니다.
- `PI_AGENT_WORKER_TOKEN`은 PC1과 PC2가 같은 값을 써야 합니다.
- `PI_ALLOWED_CLIENTS`는 PC1 private IP만 넣습니다.
- production TLS/mTLS, 중앙 감사 로그, 접근 정책은 별도 운영 범위입니다.

## 참고

- `llama.cpp` 공식 Docker 문서:
  https://github.com/ggml-org/llama.cpp/blob/master/docs/docker.md
