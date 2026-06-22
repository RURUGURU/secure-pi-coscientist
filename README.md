<div align="center">
  <img src="docs/assets/secure-pi-coscientist-banner.svg" alt="Secure PI Co-Scientist banner" width="100%">

  <h1>Secure PI Co-Scientist</h1>

  <p>
    <strong>병원/연구실 내부망을 가정한 local LLM 기반 co-scientist와 PC1/PC2 보안 경계 데모</strong>
  </p>

  <p>
    <a href="docs/installation.ko.md"><strong>설치 방법</strong></a>
    ·
    <a href="docs/usage.ko.md"><strong>사용 방법</strong></a>
    ·
    <a href="docs/examples.ko.md"><strong>예시</strong></a>
    ·
    <a href="docs/two_machine_setup.ko.md"><strong>PC1/PC2 연결</strong></a>
    ·
    <a href="docs/README.en.md"><strong>English</strong></a>
  </p>

  <p>
    <img alt="Python" src="https://img.shields.io/badge/Python-3.10%2B-3776AB?style=for-the-badge&logo=python&logoColor=white">
    <img alt="Dependencies" src="https://img.shields.io/badge/Dependencies-stdlib--only-0B6E4F?style=for-the-badge">
    <img alt="LLM" src="https://img.shields.io/badge/LLM-local%20llama.cpp-6B4EFF?style=for-the-badge">
    <img alt="Tests" src="https://img.shields.io/badge/Tests-272%20passing-1F883D?style=for-the-badge">
  </p>

  <p>
    <img alt="Data" src="https://img.shields.io/badge/Data-synthetic%20only-555555?style=flat-square">
    <img alt="Network" src="https://img.shields.io/badge/Network-direct%20numeric%20IP-2F6FED?style=flat-square">
    <img alt="Security" src="https://img.shields.io/badge/Security-public%20release%20validator-B42318?style=flat-square">
    <img alt="Visibility" src="https://img.shields.io/badge/GitHub-private-lightgrey?style=flat-square">
  </p>
</div>

---

## 한 줄 요약

**Secure PI Co-Scientist**는 연구 질문/approval을 담당하는 PC1 역할과
private data/local `llama.cpp`/Sentinel/data analysis를 담당하는 PC2 역할을
분리해서 검증하는 co-scientist 스타일의 **local-first minimal secure demo**입니다.

PC1/PC2는 먼저 **논리적 역할 분리**입니다. 한 컴퓨터에서 rehearsal로 흐름을
확인할 수 있고, 필요할 때만 두 장비를 direct numeric IP로 연결해 같은 경계를
실제 네트워크에서 검증합니다.

목표는 SOTA 성능 검증이 아니라, 아래 구조가 실제로 분리되어 동작하는지
보여주는 것입니다.

| 구분 | 역할 | private data 접근 |
| --- | --- | --- |
| **PC1** | Web UI, goal session, human approval, report review | 없음 |
| **PC2** | secure worker, local LLM, data analysis, Sentinel, artifacts | 있음 |

PC1은 `manifest_id`, `artifact_id` 같은 안전한 ID만 보내고, PC2는 raw path,
patient row, private artifact를 외부로 내보내지 않습니다. PC2가 공개해도
되는 card/event/report만 PC1으로 반환합니다.

## 처음에 보는 구성도

```mermaid
flowchart LR
  User["연구자"] --> PC1["PC1: Web UI / CLI"]
  PC1 --> Goal["Goal Store"]
  Goal --> Approval["Human Approval"]
  Approval --> Client["RemoteWorkerClient"]
  Client -->|"http://<pc2-private-ip>:9000"| Worker["PC2 Secure Worker"]

  subgraph Private["PC2 Private Boundary"]
    Worker --> Registry["Command Registry"]
    Registry --> Data["Data Analysis Addons"]
    Registry --> LLM["Local llama.cpp<br/>127.0.0.1:8080"]
    Data --> Release["Sentinel + Public Release Validator"]
    LLM --> Release
    Release --> Public["Public Cards / Events / Reports"]
  end

  Public --> Client
  Client --> Goal
  Goal --> Report["Final Report"]
```

## 동작 흐름

```mermaid
sequenceDiagram
  participant R as 연구자
  participant P as PC1 PI Orchestrator
  participant W as PC2 Secure Worker
  participant L as PC2 Local LLM
  participant S as Sentinel

  R->>P: goal 생성 / 연구 질문 입력
  P->>P: 안전한 step proposal 생성
  R->>P: human approval
  P->>W: manifest_id 기반 data preflight 요청
  W->>S: 공개 가능 card 검증
  W-->>P: public DataAnalysisCard 반환
  P->>P: hypothesis / review / evolve proposal 생성
  R->>P: human approval
  P->>W: local LLM step 요청
  W->>L: loopback LLM 호출
  W->>S: LLM 출력 공개 가능성 검증
  W-->>P: public event/report 반환
```

LLM step과 experiment step은 data preflight 결과가 public card로 먼저
나오기 전에는 실행되지 않습니다.

## 구현된 기능

| 기능 | 상태 |
| --- | --- |
| local co-scientist CLI loop | 구현 |
| stdlib Web UI와 goal API | 구현 |
| persistent goal mode | 구현 |
| human approval gate | 구현 |
| PC2 secure worker | 구현 |
| one-machine worker/client/report rehearsal | 구현 |
| optional direct numeric-IP PC1/PC2 smoke scripts | 구현 |
| local `llama.cpp` backend boundary | 구현 |
| deterministic data-analysis addons | 구현 |
| Sentinel/public release validator | 구현 |
| evidence validator와 go/no-go gate | 구현 |
| regression suite | `272` tests passing |

구현 범위가 아닌 것:

- 실제 환자 데이터 처리
- 실제 안저영상 training
- SOTA 또는 임상 성능 검증
- production TLS/mTLS 구성
- 병원 보안 심의 완료
- 의료기기 수준 검증
- 논문형 ranking tournament, proximity search, 다중 후보 debate loop

## 빠른 시작

자세한 절차는 [설치 방법](docs/installation.ko.md)과
[사용 방법](docs/usage.ko.md)을 보세요.

```bash
git clone https://github.com/RURUGURU/secure-pi-coscientist.git
cd secure-pi-coscientist

PYTHONPATH=src python3 -m unittest discover -s tests -v
PYTHONPATH=src python3 scripts/check_plan_consistency.py
PYTHONPATH=src python3 scripts/run_local_rehearsal_smoke.py --session-id local-rehearsal-readme
```

`run_local_rehearsal_smoke.py`는 한 컴퓨터에서 worker/client/report 흐름을
빠르게 확인합니다. 원격 PC2 연결 전 가장 작은 smoke입니다.

local LLM 실사용 smoke는 `llama.cpp`를 준비한 뒤 별도로 실행합니다.

```bash
llama-server -hf unsloth/Qwen3.5-4B-GGUF:UD-Q4_K_XL --host 127.0.0.1 --port 8080
```

다른 터미널에서:

```bash
export LLAMA_CPP_BASE_URL=http://127.0.0.1:8080
export LLAMA_CPP_MODEL=qwen3.5-4b

PYTHONPATH=src python3 scripts/run_coscientist_demo.py --case safe_demo --backend llama_cpp
```

Web UI:

```bash
PYTHONPATH=src python3 scripts/run_web_demo.py --host 127.0.0.1 --port 8765
```

브라우저에서 `http://127.0.0.1:8765`를 엽니다.

## 선택: 실제 PC1/PC2 direct-IP 흐름

```text
PC2: local LLM 실행
PC2: secure worker 실행
PC1: Web UI 실행
PC1: worker smoke check
PC1: goal 생성
PC1: proposal 확인 후 승인
PC2: data analysis / local LLM step 실행
PC1: public report 확인
```

분리 실행이 필요할 때는 [PC1/PC2 연결 가이드](docs/two_machine_setup.ko.md)와
[direct IP runbook](docs/direct_ip_access.md)을 보세요.

## 예시

| 예시 | 설명 |
| --- | --- |
| `safe_demo` | Sentinel을 통과하고 2-round co-scientist loop가 완료되는 합성 예시 |
| `phi_leak` | patient-like ID/path가 포함되어 Sentinel에서 차단되는 예시 |
| `examples/synthetic_fundus_manifest.csv` | PC2가 private 파일을 갖고 있다는 전제를 흉내 내는 합성 manifest |
| `examples/synthetic_metrics.json` | public metric 분석 예시 |
| `examples/public_report_artifact.json` | PC2가 공개해도 되는 artifact 예시 |

실행 예시는 [예시 문서](docs/examples.ko.md)에 정리되어 있습니다.

## 문서 구조

| 문서 | 내용 |
| --- | --- |
| [docs/README.ko.md](docs/README.ko.md) | 한국어 문서 허브 |
| [docs/installation.ko.md](docs/installation.ko.md) | 설치 방법과 환경 준비 |
| [docs/usage.ko.md](docs/usage.ko.md) | CLI, Web UI, goal mode 사용법 |
| [docs/examples.ko.md](docs/examples.ko.md) | safe/blocked/data-analysis 예시 |
| [docs/two_machine_setup.ko.md](docs/two_machine_setup.ko.md) | 선택적 PC1/PC2 direct-IP 연결 절차 |
| [docs/coscientist_comparison.ko.md](docs/coscientist_comparison.ko.md) | 논문형 co-scientist와 이 demo의 차이 |
| [docs/README.en.md](docs/README.en.md) | English guide |
| [docs/architecture.md](docs/architecture.md) | system architecture |
| [docs/implementation_plan.md](docs/implementation_plan.md) | implementation phases |
| [docs/direct_ip_access.md](docs/direct_ip_access.md) | detailed PC1/PC2 runbook |
| [docs/pi_agent_addon_authoring.md](docs/pi_agent_addon_authoring.md) | addon 작성법 |
| [docs/pi_agent_goal_state_machine.md](docs/pi_agent_goal_state_machine.md) | goal 상태 전이 |
| [docs/pi_agent_data_analysis_loop.md](docs/pi_agent_data_analysis_loop.md) | data-analysis loop |
| [docs/pi_agent_threat_model.md](docs/pi_agent_threat_model.md) | threat model |
| [docs/pi_agent_acceptance_audit.md](docs/pi_agent_acceptance_audit.md) | acceptance audit |
| [docs/pi_agent_red_team_cases.json](docs/pi_agent_red_team_cases.json) | red-team case registry |
| [docs/pi_agent_red_team_coverage.json](docs/pi_agent_red_team_coverage.json) | red-team evidence map |
| [docs/verification_report.md](docs/verification_report.md) | verification summary |
| [docs/github_publish_checklist.md](docs/github_publish_checklist.md) | private GitHub checklist |
| [scripts/run_local_rehearsal_smoke.py](scripts/run_local_rehearsal_smoke.py) | one-machine rehearsal |
| [scripts/print_two_machine_runbook.py](scripts/print_two_machine_runbook.py) | generated PC1/PC2 commands |
| [scripts/pi_agent_go_no_go.py](scripts/pi_agent_go_no_go.py) | final deployment gate |

## 저장소 구조

```text
src/pi_agent/
  addons/       data-analysis and report addons
  contracts/    public card/report validators
  goals/        durable goal store and approval logic
  llm/          llama.cpp backend
  remote/       PC1 remote worker client
  web/          stdlib Web UI/API
  worker/       PC2 secure worker

scripts/        runbooks, preflights, smoke checks, validators
docs/           한국어/영어 문서, architecture, threat model, audit docs
examples/       synthetic manifests, metrics, public artifacts
tests/          stdlib unittest suite
```

## 안전 고지

이 저장소는 private synthetic demo입니다. 실제 환자 데이터, 실제 병원망,
임상 연구 workflow에 붙이려면 transport security, access policy, audit
logging, privacy review, red-team 검증을 별도로 수행해야 합니다.

## License

No license is selected. Keep this repository private unless reuse and
redistribution terms are decided.
