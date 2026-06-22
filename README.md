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
    <img alt="Tests" src="https://img.shields.io/badge/Tests-273%20passing-1F883D?style=for-the-badge">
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

**Secure PI Co-Scientist**는 병원/연구실처럼 외부 LLM에 데이터를 바로 보내기
어려운 환경을 위한 local-first co-scientist 프로토타입입니다.

연구자가 질문을 입력하면 시스템은 합성 데이터를 기준으로 데이터 점검,
가설 제안, 검토, 수정안 생성, 리포트 생성을 순서대로 실행합니다. LLM은
`llama.cpp`로 로컬에서 호출하고, 외부로 보여줄 수 있는 내용은
public card/report 형태로만 정리합니다.

첫 실행은 한 컴퓨터에서 가능합니다. 필요하면 나중에 사용자 화면과 secure
worker를 서로 다른 장비로 나누어 direct numeric IP로 연결할 수 있습니다.

## 왜 필요한가

co-scientist 스타일 agent는 연구 질문을 여러 단계로 쪼개고, 가설을 만들고,
검토하고, 다시 고치는 흐름을 자동화합니다. 문제는 병원/연구실 데이터는
상용 LLM이나 외부 서버로 쉽게 보낼 수 없다는 점입니다.

이 저장소는 아래 질문에 답하기 위한 작은 실행 예시입니다.

- local LLM만 써도 co-scientist처럼 질문-분석-가설-리포트 흐름을 만들 수 있는가?
- private data는 secure worker 쪽에 두고, UI에는 안전한 요약만 보여줄 수 있는가?
- LLM이 만든 문장이나 분석 결과를 공개하기 전에 Sentinel/release validator로 점검할 수 있는가?
- 한 컴퓨터에서 먼저 연습하고, 필요할 때 내부망의 다른 장비로 분리할 수 있는가?

## 어떻게 동작하나

```mermaid
flowchart LR
  User["연구자"] --> UI["Web UI / CLI"]
  UI --> Goal["Goal + Approval"]
  Goal --> Worker["Secure Worker"]

  subgraph Local["Local Secure Runtime"]
    Worker --> Registry["Command Registry"]
    Registry --> Data["Data Analysis Addons"]
    Registry --> LLM["Local llama.cpp<br/>127.0.0.1:8080"]
    Data --> Release["Sentinel + Public Release Validator"]
    LLM --> Release
    Release --> Public["Public Cards / Events / Reports"]
  end

  Public --> Goal
  Goal --> Report["Final Report"]
```

실행 흐름은 다음과 같습니다.

```mermaid
sequenceDiagram
  participant R as 연구자
  participant P as PI Orchestrator
  participant W as Secure Worker
  participant L as Local LLM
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

즉, private row/path를 직접 UI로 가져오는 대신, worker가 data를 확인하고
공개 가능한 card만 돌려줍니다. LLM step은 data preflight 결과가 public card로
먼저 나온 뒤에만 진행됩니다.

## 바로 해볼 수 있는 것

| 할 일 | 실행되는 것 |
| --- | --- |
| one-machine rehearsal | 한 컴퓨터에서 worker/client/report 흐름 확인 |
| Web UI | 브라우저에서 goal 생성, approval, public report 확인 |
| local LLM 확인 | `llama.cpp`가 준비된 경우 실제 local LLM 호출 |
| safe/blocked examples | safe flow와 Sentinel 차단 flow 확인 |
| 장비 분리 실행 | 필요할 때 UI 장비와 worker 장비를 direct-IP로 분리 |

## 빠른 시작

패키지 설치 없이 먼저 전체 동작과 테스트를 확인합니다.

```bash
git clone https://github.com/RURUGURU/secure-pi-coscientist.git
cd secure-pi-coscientist

PYTHONPATH=src python3 -m unittest discover -s tests -v
PYTHONPATH=src python3 scripts/check_plan_consistency.py
PYTHONPATH=src python3 scripts/run_local_rehearsal_smoke.py --session-id local-rehearsal-readme
```

`run_local_rehearsal_smoke.py`는 한 컴퓨터에서 worker/client/report 흐름을
빠르게 확인합니다.

브라우저 UI는 이렇게 실행합니다.

```bash
PYTHONPATH=src python3 scripts/run_web_demo.py --host 127.0.0.1 --port 8765
```

브라우저에서 `http://127.0.0.1:8765`를 엽니다.

## Local LLM 연결

`llama.cpp`가 준비되어 있으면 실제 local LLM으로 흐름을 확인할 수 있습니다.

```bash
llama-server -hf unsloth/Qwen3.5-4B-GGUF:UD-Q4_K_XL --host 127.0.0.1 --port 8080
```

다른 터미널에서:

```bash
export LLAMA_CPP_BASE_URL=http://127.0.0.1:8080
export LLAMA_CPP_MODEL=qwen3.5-4b

PYTHONPATH=src python3 scripts/run_coscientist_demo.py --case safe_demo --backend llama_cpp
```

LLM이 없거나 연결되지 않으면 fake 답변으로 조용히 넘어가지 않고
`waiting_for_llm` 또는 `llama_cpp_unavailable` 상태를 반환합니다.

## 장비를 나누고 싶을 때

처음부터 두 대가 필요하지는 않습니다. 한 컴퓨터에서 rehearsal을 통과한 뒤,
필요할 때만 UI 장비와 secure worker 장비를 분리합니다.

- worker 장비: local LLM, data analysis, Sentinel, artifact 관리
- UI 장비: Web UI, goal 관리, approval, public report 확인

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

## 현재 범위

이 프로젝트는 연구실용 프로토타입입니다. 실제 환자 데이터 처리, 실제 안저영상
training, SOTA 또는 임상 성능 검증, production TLS/mTLS 구성, 병원 보안 심의,
의료기기 수준 검증은 포함하지 않습니다.

현재 source check 기준:

```text
273 tests passing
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

이 저장소에는 합성 데이터만 포함되어 있습니다. 실제 환자 데이터, 실제
병원망, 임상 연구 workflow에 붙이려면 transport security, access policy,
audit logging, privacy review, red-team 검증을 별도로 수행해야 합니다.

## License

No license is selected. Keep this repository private unless reuse and
redistribution terms are decided.
