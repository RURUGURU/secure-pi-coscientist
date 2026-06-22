<div align="center">
  <img src="docs/assets/secure-pi-coscientist-banner.svg" alt="Secure PI Co-Scientist banner" width="100%">

  <h1>Secure PI Co-Scientist</h1>

  <p>
    <strong>병원/연구실 내부망을 위한 local LLM 기반 secure co-scientist</strong>
  </p>

  <p>
    <a href="docs/installation.ko.md"><strong>설치 방법</strong></a>
    ·
    <a href="docs/usage.ko.md"><strong>사용 방법</strong></a>
    ·
    <a href="docs/examples.ko.md"><strong>예시</strong></a>
    ·
    <a href="docs/two_machine_setup.ko.md"><strong>장비 분리</strong></a>
    ·
    <a href="docs/README.en.md"><strong>English</strong></a>
  </p>

  <p>
    <img alt="Python" src="https://img.shields.io/badge/Python-3.10%2B-3776AB?style=for-the-badge&logo=python&logoColor=white">
    <img alt="Dependencies" src="https://img.shields.io/badge/Dependencies-stdlib--only-0B6E4F?style=for-the-badge">
    <img alt="LLM" src="https://img.shields.io/badge/LLM-local%20llama.cpp-6B4EFF?style=for-the-badge">
    <img alt="Tests" src="https://img.shields.io/badge/Tests-274%20passing-1F883D?style=for-the-badge">
  </p>

  <p>
    <img alt="Data" src="https://img.shields.io/badge/Data-synthetic%20only-555555?style=flat-square">
    <img alt="Network" src="https://img.shields.io/badge/Network-direct%20numeric%20IP-2F6FED?style=flat-square">
    <img alt="Security" src="https://img.shields.io/badge/Security-public%20release%20validator-B42318?style=flat-square">
    <img alt="Visibility" src="https://img.shields.io/badge/GitHub-private-lightgrey?style=flat-square">
  </p>
</div>

---

## 무엇인가

**Secure PI Co-Scientist**는 병원/연구실 내부망을 위한 co-scientist 스타일
연구 자동화 시스템입니다.

핵심은 모델 성능 경쟁이 아니라 **PI 역할**과 **secure worker 역할**을
분리하고, 두 역할이 정해진 harness를 통해서만 소통하게 만드는 것입니다.
연구자는 PC1에서 질문을 만들고 승인하며, PC2는 private data, local
`llama.cpp`, Sentinel, PI Agent addon을 이용해 실행합니다. PC1으로 돌아오는
것은 raw path나 row가 아니라 public card/event/report뿐입니다.

한 줄로 말하면, 이 저장소는 **연구 질문 -> data preflight -> human
approval -> local LLM/data analysis -> Sentinel 검증 -> public report**가
하나의 안전한 루프로 이어지는지 보여줍니다.

## 왜 필요한가

co-scientist 스타일 agent는 연구 질문을 여러 단계로 쪼개고, 가설을 만들고,
검토하고, 다시 고치는 흐름을 자동화합니다. 문제는 병원/연구실 데이터는
상용 LLM이나 외부 서버로 쉽게 보낼 수 없다는 점입니다.

이 저장소는 그래서 “LLM이 똑똑한가?”보다 아래 질문에 집중합니다.

- PC1은 연구 질문, goal session, approval, report review만 맡고 private data를 보지 않게 만들 수 있는가?
- PC2는 private data와 local LLM을 가지고 있으면서도 공개 가능한 evidence만 반환할 수 있는가?
- LLM step은 data preflight가 만든 public evidence가 있을 때만 실행되게 만들 수 있는가?
- 분석 결과와 LLM 출력이 PC1에 오기 전에 Sentinel/public release validator를 반드시 통과하게 만들 수 있는가?

즉, local LLM 자체보다 **harness engineering**이 핵심입니다. 어떤 command가
허용되는지, 어떤 evidence만 LLM prompt로 들어가는지, 어떤 output만 공개되는지
코드와 테스트로 고정합니다.

## 어떻게 동작하나

```mermaid
flowchart LR
  User["연구자"] --> PC1["PC1 PI Role<br/>Web UI / Goal / Approval"]
  PC1 -->|"manifest_id, artifact_id,<br/>approved command"| Worker["PC2 Secure Worker"]

  subgraph PC2["PC2 Private Runtime"]
    Worker --> Registry["Command Registry"]
    Registry --> Data["PI Agent Addons"]
    Registry --> LLM["Local llama.cpp<br/>loopback only"]
    Data --> Sentinel["Sentinel + Release Validator"]
    LLM --> Sentinel
    Sentinel --> Public["Public Cards / Events / Reports"]
  end

  Public -->|"public-safe evidence only"| PC1
  PC1 --> Report["Reviewed Public Report"]
```

실행 흐름은 다음과 같습니다.

```mermaid
sequenceDiagram
  participant R as 연구자
  participant P as PC1 PI Role
  participant W as PC2 Secure Worker
  participant L as PC2 Local LLM
  participant S as Sentinel

  R->>P: goal 생성 / 연구 질문 입력
  P->>P: 안전한 step proposal 생성
  R->>P: human approval
  P->>W: manifest_id 기반 data preflight 요청
  W->>S: private row/path 제거 및 공개 가능 card 검증
  W-->>P: public DataAnalysisCard 반환
  P->>P: released evidence refs로 LLM step proposal 생성
  R->>P: human approval
  P->>W: public harness evidence bundle 전달
  W->>L: local llama.cpp 호출
  W->>S: LLM 출력 공개 가능성 검증
  W-->>P: public event/report 반환
```

PI role은 `manifest_id`, `artifact_id`, `evidence_ref` 같은 안전한 ID만
보냅니다. Secure worker는 그 ID를 PC2 내부 registry에서 private file로
해석하고, 공개 가능한 요약만 되돌립니다. LLM step은 PC1이 직접 작성한 자유
텍스트가 아니라 PC2가 이미 release한 public evidence refs로 다시 구성된
`pi_agent_public_harness.v1` bundle을 받습니다.

## 무엇을 해볼 수 있나

| 할 일 | 실행되는 것 |
| --- | --- |
| Web UI | goal 생성, step proposal, human approval, public report review |
| Secure worker | local LLM 호출, PI Agent addon 실행, Sentinel 검증 |
| Direct-IP 실행 | PC1과 PC2를 숫자 IP로 연결해 같은 harness 경계 확인 |
| CLI examples | `safe_demo`, `phi_leak`로 통과/차단 흐름 확인 |
| PI Agent addon 작성 | 새 기능을 `CommandSpec` + addon + public release contract로 연결 |

## 빠른 시작

패키지 설치 없이 repository 상태와 public contract 테스트를 먼저 확인합니다.

```bash
git clone https://github.com/RURUGURU/secure-pi-coscientist.git
cd secure-pi-coscientist

PYTHONPATH=src python3 -m unittest discover -s tests -v
PYTHONPATH=src python3 scripts/check_plan_consistency.py
```

Local LLM을 준비한 뒤 PC2 역할에서 `llama.cpp`를 실행합니다.

```bash
llama-server -hf unsloth/Qwen3.5-4B-GGUF:UD-Q4_K_XL --host 127.0.0.1 --port 8080
```

다른 터미널에서:

```bash
export LLAMA_CPP_BASE_URL=http://127.0.0.1:8080
export LLAMA_CPP_MODEL=qwen3.5-4b

PYTHONPATH=src python3 scripts/check_llama_cpp.py
PYTHONPATH=src python3 scripts/run_coscientist_demo.py --case safe_demo --backend llama_cpp
```

브라우저 UI는 이렇게 실행합니다.

```bash
PYTHONPATH=src python3 scripts/run_web_demo.py --host 127.0.0.1 --port 8765
```

브라우저에서 `http://127.0.0.1:8765`를 엽니다.

## PC1/PC2로 나누어 실행

PC2는 local LLM과 private registry를 가진 secure worker입니다.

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

PC1은 worker URL과 token만 알고 Web UI를 실행합니다.

```bash
export PI_WORKER_URL='http://<pc2-private-ip>:9000'
export PI_AGENT_WORKER_TOKEN='<same-random-session-token>'
export PI_AGENT_WEB_TOKEN='<web-session-token>'

PYTHONPATH=src python3 scripts/run_web_demo.py --host 127.0.0.1 --port 8765
```

자세한 절차는 [장비 분리 가이드](docs/two_machine_setup.ko.md)와
[direct IP runbook](docs/direct_ip_access.md)에 있습니다.

## 예시

| 예시 | 설명 |
| --- | --- |
| `safe_demo` | Sentinel을 통과하고 2-round co-scientist loop가 완료되는 합성 예시 |
| `phi_leak` | patient-like ID/path가 포함되어 Sentinel에서 차단되는 예시 |
| `examples/synthetic_fundus_manifest.csv` | PC2가 private 파일을 갖고 있다는 전제를 흉내 내는 합성 manifest |
| `examples/synthetic_metrics.json` | public metric 분석 예시 |
| `examples/public_report_artifact.json` | PC2가 공개해도 되는 artifact 예시 |

실행 예시는 [예시 문서](docs/examples.ko.md)에 정리되어 있습니다.

## 확장 방식

새 기능은 PI Agent addon으로 붙입니다. 여기서 addon은 임시 plugin이 아니라
PI Agent가 기능을 호출하는 기본 단위입니다.

```text
CommandSpec
-> PI Agent addon / worker function
-> Sentinel + public release validator
-> PublicCard / PublicEventEnvelope / PublicReportCard
```

addon은 PC2에서 private data나 local LLM을 사용할 수 있지만, PC1으로는
검증된 public output만 반환해야 합니다. 자세한 작성 규칙은
[addon 작성법](docs/pi_agent_addon_authoring.md)에 있습니다.

## 로컬 계약 검증

PC1/PC2 네트워크 연결 전에도 같은 public contract를 loopback에서 확인할 수
있습니다.

```bash
PYTHONPATH=src python3 scripts/run_loopback_contract_check.py --session-id local-check-readme
```

이 명령은 worker/client/report 계약과 public output 검증을 확인합니다.

## 기본 패키지와 운영 연결

이 저장소에는 합성 예시와 안전한 기본 harness가 포함되어 있습니다. 실제
환자 데이터, 안저영상 training, 병원 내부 registry, 장기 artifact storage,
TLS/mTLS, 접근 정책, 감사 로그는 기관 환경에 맞게 PC2 addon과 운영 설정으로
연결해야 합니다.

이 시스템은 SOTA나 임상 성능을 주장하지 않습니다. 목표는 private data를 PC2에
두고, PC1에는 public-safe evidence와 report만 전달되는 구조를 안정적으로
확장해 가는 것입니다.

현재 source check 기준:

```text
274 tests passing
```

## 문서 구조

| 문서 | 내용 |
| --- | --- |
| [docs/README.ko.md](docs/README.ko.md) | 한국어 문서 허브 |
| [docs/installation.ko.md](docs/installation.ko.md) | 설치 방법과 환경 준비 |
| [docs/usage.ko.md](docs/usage.ko.md) | CLI, Web UI, goal mode 사용법 |
| [docs/examples.ko.md](docs/examples.ko.md) | safe/blocked/data-analysis 예시 |
| [docs/two_machine_setup.ko.md](docs/two_machine_setup.ko.md) | 장비 분리 실행이 필요할 때의 절차 |
| [docs/coscientist_comparison.ko.md](docs/coscientist_comparison.ko.md) | 논문형 co-scientist와 이 프로젝트의 차이 |
| [docs/pi_agent_addon_authoring.md](docs/pi_agent_addon_authoring.md) | addon 작성법 |

architecture, threat model, audit, red-team 문서는 [docs/](docs/)에 함께
정리되어 있습니다.

## 저장소 구조

```text
src/pi_agent/
  addons/       PI Agent data-analysis and report addons
  contracts/    public card/report validators
  goals/        durable goal store and approval logic
  llm/          llama.cpp backend
  remote/       PC1 remote worker client
  web/          stdlib Web UI/API
  worker/       PC2 secure worker

scripts/        runbooks, preflights, contract checks, validators
docs/           한국어/영어 문서, architecture, threat model, audit docs
examples/       synthetic manifests, metrics, public artifacts
tests/          stdlib unittest suite
```

## 안전 고지

이 저장소에는 합성 데이터만 포함되어 있습니다. 실제 환자 데이터, 실제
병원망, 임상 연구 workflow에 붙일 때는 transport security, access policy,
audit logging, privacy review, red-team 검증을 기관 정책에 맞게 적용해야
합니다.

## License

현재 별도 license를 선택하지 않았습니다. 재사용과 재배포 조건을 정하기 전까지
private repository로 유지합니다.
