# Secure PI Co-Scientist 한글 가이드

Secure PI Co-Scientist는 병원/연구실 환경에서 필요한 **PC1/PC2 분리형
co-scientist 데모**입니다. 성능 향상이나 실제 안저영상 학습을 증명하는
프로젝트가 아니라, 다음 구조가 실제로 동작하는지 보여주는 데모입니다.

```text
PC1: 연구자 UI, goal 관리, human approval, report 확인
PC2: private data, local llama.cpp, Sentinel, data analysis, experiment worker
```

핵심 원칙은 간단합니다.

- PC2가 private data와 local LLM을 가진다.
- PC1은 raw path, patient row, private artifact를 직접 받지 않는다.
- PC2는 public-safe card/event/report만 PC1에 돌려준다.
- LLM이 없으면 mock으로 속이지 않고 `waiting_for_llm` 또는
  `llama_cpp_unavailable`로 명확히 실패한다.

## 구현 완료 범위

이번 저장소 기준으로 구현된 범위입니다.

| 기능 | 상태 |
| --- | --- |
| local co-scientist CLI loop | 구현 |
| stdlib Web UI | 구현 |
| persistent goal mode | 구현 |
| human approval gate | 구현 |
| PC2 secure worker | 구현 |
| direct numeric-IP PC1/PC2 연결 점검 | 구현 |
| local `llama.cpp` backend | 구현 |
| data-analysis addons | 구현 |
| Sentinel/public release validator | 구현 |
| evidence validator / go-no-go gate | 구현 |
| regression tests | `268`개 통과 |

구현하지 않은 범위입니다.

- 실제 환자 데이터 처리
- 실제 안저영상 training
- SOTA 성능 검증
- production TLS/mTLS 구성
- 병원 보안 심의 완료
- 의료기기 수준 검증

## 전체 구조

```mermaid
flowchart LR
  User["Researcher"] --> PC1["PC1 Web UI / CLI"]
  PC1 --> Goal["Goal Store"]
  Goal --> Approval["Approval Gate"]
  Approval --> Client["RemoteWorkerClient"]
  Client -->|"http://<pc2-private-ip>:9000"| Worker["PC2 Secure Worker"]

  subgraph PC2["PC2 Private Boundary"]
    Worker --> Commands["Command Registry"]
    Commands --> Data["Data Analysis Addons"]
    Commands --> LLM["llama.cpp\n127.0.0.1:8080"]
    Data --> Release["Sentinel + Release Validator"]
    LLM --> Release
    Release --> Public["Public Cards / Events / Reports"]
  end

  Public --> Client
  Client --> Goal
```

## 설치 없이 확인하기

이 저장소는 Python stdlib 기반입니다. Python 패키지 설치 없이 테스트할 수
있습니다.

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
PYTHONPATH=src python3 scripts/check_plan_consistency.py
```

현재 검증된 결과:

```text
Ran 268 tests in 96.406s
OK
```

## local LLM 준비

`llama.cpp` 서버를 PC2 또는 local test machine에서 실행합니다.

```bash
llama-server -hf unsloth/Qwen3.5-4B-GGUF:UD-Q4_K_XL --host 127.0.0.1 --port 8080
```

다른 터미널에서:

```bash
export LLAMA_CPP_BASE_URL=http://127.0.0.1:8080
export LLAMA_CPP_MODEL=qwen3.5-4b
PYTHONPATH=src python3 scripts/check_llama_cpp.py
```

기본 정책:

- `LLAMA_CPP_BASE_URL`은 loopback만 허용한다.
- remote LLM endpoint는 기본 차단된다.
- endpoint가 없으면 mock fallback 없이 실패한다.

## local co-scientist CLI

```bash
export LLAMA_CPP_BASE_URL=http://127.0.0.1:8080
export LLAMA_CPP_MODEL=qwen3.5-4b

PYTHONPATH=src python3 scripts/run_coscientist_demo.py --case safe_demo --backend llama_cpp
PYTHONPATH=src python3 scripts/run_coscientist_demo.py --case phi_leak --backend llama_cpp
```

예상 동작:

```text
safe_demo -> completed
phi_leak -> blocked_by_sentinel_v1
```

## Web UI 실행

```bash
PYTHONPATH=src python3 scripts/run_web_demo.py --host 127.0.0.1 --port 8765
```

브라우저:

```text
http://127.0.0.1:8765
```

공유 장비나 원격 접속 상황에서는 API token을 설정합니다.

```bash
export PI_AGENT_WEB_TOKEN='<random-session-token>'
PYTHONPATH=src python3 scripts/run_web_demo.py --host 127.0.0.1 --port 8765
```

## 두 대 PC 실행 방식

PC2에서 worker를 실행합니다.

```bash
export PI_AGENT_WORKER_TOKEN='<random-session-token>'
export PI_ALLOWED_CLIENTS='<pc1-private-ip>'
export LLAMA_CPP_BASE_URL=http://127.0.0.1:8080
export LLAMA_CPP_MODEL=qwen3.5-4b

PYTHONPATH=src python3 scripts/run_secure_worker.py \
  --host <pc2-private-ip> \
  --port 9000 \
  --dataset-manifest synthetic-demo=/absolute/path/on/pc2/manifest.csv \
  --metrics-file baseline-metrics=/absolute/path/on/pc2/metrics.json \
  --public-artifact pub-report-abc123=/absolute/path/on/pc2/public_report.json
```

PC1에서 worker를 점검합니다.

```bash
export PI_WORKER_URL='http://<pc2-private-ip>:9000'
export PI_AGENT_WORKER_TOKEN='<same-random-session-token>'

PYTHONPATH=src python3 scripts/check_direct_ip.py \
  --worker-url "$PI_WORKER_URL" \
  --run-smoke \
  --check-llm \
  --manifest-id synthetic-demo \
  --artifact-id pub-report-abc123 \
  --session-id demo-session-001
```

최종 go/no-go:

```bash
PYTHONPATH=src python3 scripts/pi_agent_go_no_go.py \
  --pc2-readiness runs/direct_ip_smoke/<pc2>_readiness.json \
  --direct-ip runs/direct_ip_smoke/<pc1>_to_<pc2>_with_llm.json
```

## Goal mode 흐름

```text
Create Goal
-> Ask research question
-> propose analyze_data
-> human approval
-> run PC2 data analysis
-> review public DataAnalysisCard
-> propose hypothesis/review/evolve
-> human approval
-> run PC2 local LLM step
-> finalize public report
```

LLM step이나 experiment step은 data preflight 결과가 public card로 먼저
나오기 전에는 실행되지 않습니다.

## 문서 목록

- [architecture.md](architecture.md): 전체 구조
- [direct_ip_access.md](direct_ip_access.md): PC1/PC2 실행 runbook
- [pi_agent_addon_authoring.md](pi_agent_addon_authoring.md): addon 작성법
- [pi_agent_goal_state_machine.md](pi_agent_goal_state_machine.md): goal 상태 전이
- [pi_agent_data_analysis_loop.md](pi_agent_data_analysis_loop.md): 데이터 분석 루프
- [pi_agent_threat_model.md](pi_agent_threat_model.md): threat model
- [pi_agent_acceptance_audit.md](pi_agent_acceptance_audit.md): acceptance audit
- [verification_report.md](verification_report.md): 검증 리포트

## 주의

이 저장소는 private synthetic demo입니다. 실제 환자 데이터에 쓰려면 최소한
transport security, access policy, audit logging, privacy review, red-team
검증이 별도로 필요합니다.
