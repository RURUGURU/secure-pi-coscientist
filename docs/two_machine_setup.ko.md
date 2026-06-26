# PC1/PC2 direct-IP 연결

이 문서는 PC1과 PC2를 숫자 IP로 직접 연결하는 실행 절차입니다.

## 역할

| 장비 | 역할 |
| --- | --- |
| PC1 | Web UI, goal session, human approval, report review |
| PC2 | secure worker, local LLM, private data, Sentinel, artifacts |

PC1은 private file path나 patient row를 받지 않습니다. PC2는 안전한 ID를
로컬 파일로 해석하고, 공개 가능한 card/event/report만 반환합니다.

## 1. IP 확인

PC1과 PC2에서 각자 private IP를 확인합니다.

Linux/macOS:

```bash
hostname -I 2>/dev/null || ipconfig getifaddr en0
```

Windows PowerShell:

```powershell
Get-NetIPAddress -AddressFamily IPv4
```

이후 문서의 placeholder를 실제 값으로 바꿉니다.

```text
<pc1-private-ip>
<pc2-private-ip>
```

## 2. PC2 local LLM 실행

PC2에서:

```bash
llama-server -hf unsloth/Qwen3.5-4B-GGUF:UD-Q4_K_XL --host 127.0.0.1 --port 8080
```

GPU로 실행하려면 `llama.cpp` CUDA 빌드에 `-ngl 99`처럼 GPU layer offload 값을
줍니다. CUDA toolkit 설치 없이 Docker NVIDIA runtime을 쓸 수 있는 서버라면
CUDA server 이미지를 loopback에만 바인딩합니다.

```bash
docker run -d --name pi-agent-llama-gpu --gpus all --network host \
  -v "$HOME/.cache/huggingface:/root/.cache/huggingface" \
  ghcr.io/ggml-org/llama.cpp:server-cuda \
  -hf unsloth/Qwen3.5-4B-GGUF:UD-Q4_K_XL \
  --host 127.0.0.1 --port 8080 \
  -c 2048 -ngl 99 --reasoning off --reasoning-budget 0 -n 512
```

다른 PC2 터미널에서:

```bash
export LLAMA_CPP_BASE_URL=http://127.0.0.1:8080
export LLAMA_CPP_MODEL=qwen3.5-4b
PYTHONPATH=src python3 scripts/check_llama_cpp.py
curl -fsS http://127.0.0.1:8080/health
nvidia-smi
```

반복 데모나 서버 재부팅 후 자동 복구가 필요하면 수동 `docker run` 대신
[PC2 GPU worker 배포 템플릿](../deploy/pc2/README.ko.md)을 사용합니다. 그
템플릿은 GPU `llama.cpp`는 Docker Compose로, secure worker는 systemd로 띄우며
private registry path를 worker argv가 아니라 env-file에서 읽게 합니다.

## 3. PC2 readiness evidence 생성

PC2에서:

```bash
export PI_AGENT_WORKER_TOKEN='<random-session-token>'
export PI_ALLOWED_CLIENTS='<pc1-private-ip>'
export PI_DATASET_MANIFESTS='synthetic-demo=/absolute/path/on/pc2/manifest.csv'
export PI_METRICS_FILES='baseline-metrics=/absolute/path/on/pc2/metrics.json'
export PI_PUBLIC_ARTIFACTS='pub-report-abc123=/absolute/path/on/pc2/public_report.json'
export LLAMA_CPP_BASE_URL=http://127.0.0.1:8080
export LLAMA_CPP_MODEL=qwen3.5-4b

PYTHONPATH=src python3 scripts/check_pc2_readiness.py \
  --host <pc2-private-ip> \
  --port 9000 \
  --allow-client <pc1-private-ip> \
  --session-id demo-session-001 \
  --require-llm \
  --evidence-out runs/direct_ip_check/pc2_readiness.json
```

주의:

- 실제 patient-adjacent 경로를 `--dataset-manifest ID=/absolute/path` 형태로
  장기 프로세스 argv, shell history, 화면 녹화, 지원 티켓에 남기지 마세요.
- 이 저장소의 CLI는 synthetic 예시 편의를 위해 argv 매핑을 지원하지만,
  실제 운영 전에는 PC2 내부 config/env-file 방식으로 registry를 감싸는 별도
  wrapper를 두는 것이 안전합니다.

readiness evidence 검증:

```bash
PYTHONPATH=src python3 scripts/validate_pc2_readiness_evidence.py \
  runs/direct_ip_check/pc2_readiness.json \
  --require-direct-bind \
  --require-llm-ready
```

## 4. PC2 secure worker 실행

PC2에서:

```bash
export PI_AGENT_WORKER_TOKEN='<same-random-session-token>'
export PI_ALLOWED_CLIENTS='<pc1-private-ip>'
export PI_DATASET_MANIFESTS='synthetic-demo=/absolute/path/on/pc2/manifest.csv'
export PI_METRICS_FILES='baseline-metrics=/absolute/path/on/pc2/metrics.json'
export PI_PUBLIC_ARTIFACTS='pub-report-abc123=/absolute/path/on/pc2/public_report.json'
export LLAMA_CPP_BASE_URL=http://127.0.0.1:8080
export LLAMA_CPP_MODEL=qwen3.5-4b

PYTHONPATH=src python3 scripts/run_secure_worker.py \
  --host <pc2-private-ip> \
  --port 9000
```

## 5. PC1에서 SSH tunnel 기반 검증

PC1에서:

```bash
ssh -N -L 127.0.0.1:19000:<pc2-private-ip>:9000 <pc2-user>@<pc2-private-ip>
```

다른 PC1 터미널에서:

```bash
export PI_WORKER_URL='http://127.0.0.1:19000'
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
```

`PI_WORKER_TIMEOUT_SECONDS`는 PC1이 PC2 worker 응답을 기다리는 시간입니다.
local LLM 첫 호출이 느린 장비에서는 기본 10초 대신 60초 정도를 사용합니다.
raw direct HTTP 숫자 IP는 기본 차단되며, SSH tunnel 또는 HTTPS/TLS를 쓸 수 없을
때만 `--allow-insecure-http`를 붙여 검토용으로 사용합니다.

direct-IP evidence 검증:

```bash
PYTHONPATH=src python3 scripts/validate_direct_ip_evidence.py \
  runs/direct_ip_check/pc1_to_pc2_with_llm.json \
  --require-non-loopback \
  --require-llm-ready
```

## 6. PC1 Web UI 실행

PC1에서:

```bash
export PI_AGENT_WEB_TOKEN='<web-session-token>'
umask 077
cat > pc1-connection.env <<'EOF'
PI_WORKER_URL=http://127.0.0.1:19000
PI_AGENT_WORKER_TOKEN=<same-random-session-token>
PI_WORKER_TIMEOUT_SECONDS=60
EOF

PYTHONPATH=src python3 scripts/run_remote_ui_demo.py \
  --connection-env-file ./pc1-connection.env \
  --host 127.0.0.1 \
  --port 8765
```

PC2의 `.runtime/worker.env` 또는 `/etc/secure-pi-coscientist/pc2-worker.env`는
PC1으로 복사하지 않습니다. PC1에는 `PI_WORKER_URL`, `PI_AGENT_WORKER_TOKEN`,
`PI_WORKER_TIMEOUT_SECONDS`만 담은 `pc1-connection.env`를 별도로 둡니다.

브라우저:

```text
http://127.0.0.1:8765
```

## 7. 최종 go/no-go

PC1 또는 review machine에서:

```bash
PYTHONPATH=src python3 scripts/pi_agent_go_no_go.py \
  --pc2-readiness runs/direct_ip_check/pc2_readiness.json \
  --direct-ip runs/direct_ip_check/pc1_to_pc2_with_llm.json
```

go/no-go 통과 전에는 실제 PC1/PC2 실행을 완료 상태로 보고하지 않습니다.

## 8. 자동 runbook 출력

플랫폼별 명령을 다시 출력하려면:

```bash
PYTHONPATH=src python3 scripts/print_two_machine_runbook.py \
  --pc1-platform Linux \
  --pc2-platform Linux \
  --session-id demo-session-001
```

`--pc1-platform`과 `--pc2-platform`에는 `Linux`, `macOS`, `Windows`를 사용할 수
있습니다.
