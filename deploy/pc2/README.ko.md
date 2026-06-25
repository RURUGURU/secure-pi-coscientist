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
PI_DATASET_MANIFESTS=synthetic-demo=/data/a.csv;holdout-demo=/data/b.csv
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

정상 핵심 출력:

```text
worker_token=present
bind=direct_ip
allow_clients=present
dataset_manifests=ok
metrics_files=ok
public_artifacts=ok
llama_cpp=ok
pc2_readiness=ok
```

## 5. secure worker systemd 등록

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

## 6. PC1에서 붙기

PC1에서:

```bash
export PI_WORKER_URL='http://<pc2-private-ip>:9000'
export PI_AGENT_WORKER_TOKEN='<same-random-session-token>'
export PI_WORKER_TIMEOUT_SECONDS=60

PYTHONPATH=src python3 scripts/check_direct_ip.py \
  --worker-url "$PI_WORKER_URL" \
  --run-check \
  --check-llm \
  --manifest-id synthetic-demo \
  --artifact-id pub-report-abc123 \
  --session-id demo-session-001 \
  --evidence-out runs/direct_ip_check/pc1_to_pc2_with_llm.json

PYTHONPATH=src python3 scripts/run_web_demo.py --host 127.0.0.1 --port 8765
```

브라우저에서 `http://127.0.0.1:8765`를 열고:

```text
Start Synthetic Demo
-> Continue Guided Flow 반복
-> Local GPU LLM proposal 확인
-> Final Report 확인
```

## 7. 중지/재시작

```bash
sudo systemctl restart pi-agent-worker
sudo systemctl stop pi-agent-worker

docker compose --env-file /etc/secure-pi-coscientist/pc2-worker.env \
  -f /opt/secure-pi-coscientist/deploy/pc2/docker-compose.gpu.yml restart
docker compose --env-file /etc/secure-pi-coscientist/pc2-worker.env \
  -f /opt/secure-pi-coscientist/deploy/pc2/docker-compose.gpu.yml down
```

## 주의

- 이 템플릿은 리눅스 PC2 기준입니다.
- 실제 patient data 경로와 token은 Git에 커밋하지 않습니다.
- `PI_AGENT_WORKER_TOKEN`은 PC1과 PC2가 같은 값을 써야 합니다.
- `PI_ALLOWED_CLIENTS`는 PC1 private IP만 넣습니다.
- production TLS/mTLS, 중앙 감사 로그, 접근 정책은 별도 운영 범위입니다.

## 참고

- `llama.cpp` 공식 Docker 문서:
  https://github.com/ggml-org/llama.cpp/blob/master/docs/docker.md
