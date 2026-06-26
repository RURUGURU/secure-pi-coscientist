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
    <img alt="UI" src="https://img.shields.io/badge/UI-React%20%2B%20Vite-0B6E4F?style=for-the-badge">
    <img alt="LLM" src="https://img.shields.io/badge/LLM-local%20llama.cpp-6B4EFF?style=for-the-badge">
    <img alt="Tests" src="https://img.shields.io/badge/Tests-source%20OK-1F883D?style=for-the-badge">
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

**Secure PI Co-Scientist**는 병원/연구실 내부망을 위한 local LLM 기반
secure co-scientist 실행 하네스입니다.

연구자가 묻는 질문은 PI role에서 goal과 approval로 관리하고, private data와
local `llama.cpp`는 secure worker role 안에서만 사용합니다. 두 역할은 한
컴퓨터에서도 논리적으로 나눌 수 있고, 필요하면 숫자 IP로 연결된 두 장비에서
같은 계약을 확인할 수 있습니다.

가장 중요한 약속은 단순합니다.

```text
PC1/PI role: 질문, goal session, 승인, 공개 report 검토
PC2/secure worker role: private data, local LLM, Sentinel, data analysis 실행
PC1으로 돌아오는 것: raw path/row/patient id가 아니라 public card/event/report
```

따라서 이 저장소는 “모델이 얼마나 좋은가”를 측정하는 프로젝트가 아니라,
**연구 질문 -> data preflight -> human approval -> local LLM/data analysis
-> Sentinel 검증 -> public report** 흐름이 실제 코드와 테스트로 분리되어
동작하는지 확인하는 프로젝트입니다.

## 왜 필요한가

co-scientist 스타일 agent는 연구 질문을 여러 단계로 쪼개고, 가설을 만들고,
검토하고, 다시 고치는 흐름을 자동화합니다. 문제는 병원/연구실 데이터는
상용 LLM이나 외부 서버로 쉽게 보낼 수 없다는 점입니다.

이 저장소는 그래서 “LLM이 똑똑한가?”보다 아래 질문에 집중합니다.

- PC1은 연구 질문, goal session, approval, report review만 맡고 private data를 보지 않게 만들 수 있는가?
- PC2는 private data와 local LLM을 가지고 있으면서도 공개 가능한 evidence만 반환할 수 있는가?
- LLM step은 data preflight가 만든 public evidence가 있을 때만 실행되게 만들 수 있는가?
- 분석 결과와 LLM 출력이 PC1에 오기 전에 Sentinel/public release validator를 반드시 통과하게 만들 수 있는가?

즉, local LLM 자체보다 **PI Agent harness engineering**이 핵심입니다. 어떤
command가 허용되는지, 어떤 evidence만 LLM prompt로 들어가는지, 어떤 output만
공개되는지 코드와 테스트로 고정합니다.

## 어떻게 동작하나

```mermaid
flowchart LR
  User["연구자"] --> PC1["PC1 PI Role<br/>Web UI / Goal / Approval"]
  PC1 -->|"manifest_id, artifact_id,<br/>approved command"| Worker["PC2 Secure Worker"]

  subgraph PC2["PC2 Private Runtime"]
    Worker --> Registry["Command Registry"]
    Registry --> Data["PI Agent Capabilities"]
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

## 실제 Web UI 캡처

아래 화면은 Web UI에서 공개 RetinaMNIST smoke goal을 만들고, approval gate를 거쳐
data preflight, class balance, split leakage detail, metric analysis, error analysis,
subgroup metrics, model-card summary, local LLM proposal, public report를
확인하는 흐름입니다. 마지막 화면에서는 raw LLM 출력이 아니라 release validator를
통과한 public event만 표시됩니다.

최신 operator console 화면:

<img src="docs/assets/screenshots/secure-pi-operator-console-redesign.png" alt="Secure PI Co-Scientist redesigned operator console with chat, event stream, approval queue, and public report" width="100%">

모바일 operator console:

<img src="docs/assets/screenshots/secure-pi-operator-console-mobile.png" alt="Secure PI Co-Scientist mobile operator console" width="360">

원격 GPU secure worker 연결 + Web UI token mode 화면:

<img src="docs/assets/screenshots/secure-pi-remote-gpu-worker-smoke.png" alt="Secure PI Co-Scientist Web UI connected to a remote GPU secure worker without exposing raw endpoint or token" width="100%">

PC1 UI와 PC2 worker registry가 다를 때의 one-click check 화면:

<img src="docs/assets/screenshots/secure-pi-worker-registry-mismatch.png" alt="Secure PI Co-Scientist Web UI showing a PC2 worker command registry mismatch without exposing raw endpoint or token" width="100%">

`Final Report` 패널은 public source card 수, report section 수, 공개 metric 요약,
caveat 수를 먼저 보여줍니다. 이 값들은 worker가 release validator를 통과해
반환한 public report section에서만 계산됩니다. 보고서는 JSON, Markdown, HTML,
browser print/PDF 형태로 내보낼 수 있습니다.

디자인 콘셉트는 [operator-console-concept.png](docs/assets/design/operator-console-concept.png)에 보관했습니다.

`Operator Next Step` 패널은 현재 연결 상태와 goal phase를 보고 다음에 해야 할
작업을 직접 보여줍니다. PC2 worker URL이나 token은 화면에 표시하지 않고,
`loopback`, `private_overlay_ipv4`, `remote_worker` 같은 분류만 표시합니다.
`Check PC2` 버튼은 worker health, registry count, llama.cpp/GPU hint를 raw
endpoint 없이 확인합니다.

## 사용 시나리오

사용자는 테스트 스크립트를 먼저 보는 사람이 아니라, **연구 질문을 만들고,
제안된 실행 단계를 승인하고, 공개 가능한 근거와 report를 확인하는 사람**입니다.
기본 흐름은 아래처럼 진행됩니다.

```text
1. 연구자가 Web UI에서 goal을 만든다.
   예: "안저영상 모델의 오류 패턴을 보고 다음 실험 가설을 제안해줘."

2. PI role이 먼저 안전한 data preflight step을 제안한다.
   예: analyze_data {"manifest_id": "retinamnist-public"}

3. 연구자가 제안된 step을 승인한다.

4. PC2 secure worker가 private manifest를 로컬에서 읽고 data analysis를 수행한다.
   PC1에는 raw path, patient row, private artifact가 아니라 DataAnalysisCard만 온다.

5. 연구자가 공개 가능한 evidence를 보고 다음 step을 요청한다.
   예: "이 evidence만 근거로 가설을 하나 제안해줘."

6. local llama.cpp가 준비되어 있으면 PC2가 public evidence bundle만 보고
   hypothesis/review/evolve step을 실행한다.

7. Sentinel과 public release validator가 LLM 출력과 report를 검사한다.

8. 연구자는 Web UI에서 public report를 검토한다.
```

즉, 실제 사용 장면은 “CLI 테스트”가 아니라 **goal -> proposal -> approval
-> PC2 analysis/local LLM -> public report** 루프입니다.

## 가장 쉬운 실행

처음에는 실제 환자 데이터나 병원 registry를 붙이지 않고, 포함된 공개
RetinaMNIST smoke manifest로 Web UI와 secure worker를 한 번에 띄워 흐름을
확인합니다.

```bash
PYTHONPATH=src python3 scripts/run_local_user_flow.py
```

터미널에 아래처럼 표시됩니다.

```text
local_user_flow=started
web_url=http://127.0.0.1:8765
worker_url=http://127.0.0.1:<auto-port>
dataset=retinamnist-public
next_steps=Run Guided Demo -> Review public report -> Download Evidence Summary
```

브라우저에서 `web_url`을 열면 `PI Chat Console`이 먼저 보입니다. 처음에는
`Demo Mode`에서 아래 순서로 확인합니다.

```text
Run Guided Demo
-> Final Report 확인
-> Download Evidence Summary
```

`Run Guided Demo`는 공개 RetinaMNIST 예시 goal을 만들고, approval gate,
worker 실행, local LLM proposal, final report 생성을 같은 Web UI 흐름 안에서
끝까지 진행합니다. 각 단계를 직접 보고 싶으면 `New Demo Session`을 누른 뒤
`Start Goal Session`, `Approve proposal`, `Run approved step`, `Auto Continue`
버튼을 순서대로 사용할 수 있습니다. `Reset Demo`는 현재 브라우저 화면만 초기화하고
서버의 과거 public goal 기록은 삭제하지 않습니다.

이 한 명령은 한 컴퓨터 안에서 두 역할을 동시에 실행합니다.

```text
PI Chat Console / PI role
-> loopback secure worker
-> public RetinaMNIST manifest / class balance / aggregate metric / aggregate error 분석
-> public model-card style summary 생성
-> local LLM 준비 시 released public evidence 기반 hypothesis proposal
-> public DataAnalysisCard / public LLM event 반환
-> public report 생성
```

`Start Goal Session`은 입력창의 질문을 goal objective로 만들고 첫 step
proposal까지 처리합니다. 실행 전에는 `Approval Queue`에 proposal_hash와
command/args가 표시되고, 사용자는 `Approve proposal`을 누른 뒤 `Run approved
step`으로 PC2 secure worker에 보냅니다. 반복 조작을 줄이고 싶을 때만 `Auto
Continue`가 현재 상태에 맞는 한 단계를 대신 진행합니다.

Guided Flow는 다음 순서로 진행됩니다.

```text
Dataset preflight
-> Class balance
-> Split leakage detail
-> Metric analysis
-> Error analysis
-> Subgroup metrics
-> Model-card summary
-> Local GPU LLM proposal
-> Public report
```

local `llama.cpp`가 아직 준비되지 않았으면 LLM 단계는 `waiting_for_llm`으로 남고,
준비된 뒤 같은 승인 step을 다시 실행할 수 있습니다. `Agent Event Stream`은 PI,
Human Gate, secure worker, local LLM, reporter의 public event 흐름을 대화처럼
보여줍니다.

스크립트가 실제로 끝까지 도는지 CLI로 확인하려면 self-check 모드를 사용합니다.

```bash
PYTHONPATH=src python3 scripts/run_local_user_flow.py --self-check
```

정상 출력의 핵심은 아래입니다.

```text
web_health=ok
goal_created=ok
proposal_created=ok
proposal_approved=ok
approved_step_run=ok
final_report=ok
public_payload_safe=True
local_user_flow_check=ok
```

## local LLM까지 붙여 보기

`run_local_user_flow.py`는 synthetic data-analysis와 report 흐름을 바로 확인하는
가장 작은 사용자 실행입니다. local LLM 기반 co-scientist loop까지 확인하려면
PC2 역할에서 `llama.cpp`를 먼저 실행합니다.

```bash
llama-server -hf unsloth/Qwen3.5-4B-GGUF:UD-Q4_K_XL \
  --host 127.0.0.1 \
  --port 8080
```

다른 터미널에서:

```bash
export LLAMA_CPP_BASE_URL=http://127.0.0.1:8080
export LLAMA_CPP_MODEL=qwen3.5-4b

PYTHONPATH=src python3 scripts/check_llama_cpp.py
PYTHONPATH=src python3 scripts/run_coscientist_demo.py --case safe_demo --backend llama_cpp
PYTHONPATH=src python3 scripts/run_coscientist_demo.py --case phi_leak --backend llama_cpp
```

의도한 결과는 다음입니다.

```text
safe_demo -> completed
phi_leak -> blocked_by_sentinel_v1
```

`safe_demo`는 public-safe report까지 만들고, `phi_leak`는 patient-like
ID/path가 포함되어 Sentinel에서 차단됩니다.

## 개발/검증용 명령

아래 명령은 사용자가 처음 만지는 흐름이 아니라, 저장소를 수정하거나 배포 전
public contract가 깨지지 않았는지 확인하는 개발자용 검증입니다.

```bash
python3 -m pip install -e .
python3 -m unittest discover -s tests -v
python3 scripts/check_plan_consistency.py
python3 scripts/run_fresh_checkout_smoke.py
python3 scripts/run_loopback_contract_check.py --session-id local-check-readme
```

설치 없이 source checkout만 확인할 때는 아래처럼 실행합니다.

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
PYTHONPATH=src python3 scripts/check_plan_consistency.py
PYTHONPATH=src python3 scripts/run_fresh_checkout_smoke.py
PYTHONPATH=src python3 scripts/run_loopback_contract_check.py --session-id local-check-readme
```

`run_loopback_contract_check.py`는 한 컴퓨터에서 worker/client/report 계약을
검증하는 내부 smoke입니다. 정상 출력에는 `worker_analyze_data=ok`,
`worker_finalize_report=ok`, `public_payload_safe=True`가 포함됩니다.
`run_fresh_checkout_smoke.py`는 현재 checkout을 임시 디렉터리에 복사한 뒤 새
checkout 안에서 Python compile, plan consistency, local user flow self-check를
실행합니다.

## 빠른 시작

저장소를 받은 뒤 사용자가 가장 먼저 실행할 명령은 아래입니다.

```bash
git clone https://github.com/RURUGURU/secure-pi-coscientist.git
cd secure-pi-coscientist

python3 -m pip install -e .
python3 scripts/run_local_user_flow.py
```

개발자라면 그 다음에 전체 회귀를 확인합니다.

```bash
python3 -m unittest discover -s tests -v
python3 scripts/check_plan_consistency.py
```

## PC1/PC2로 나누어 실행

PC2는 local LLM과 private registry를 가진 secure worker입니다.

반복 데모나 서버 재부팅 후에도 같은 상태를 유지해야 하면
[PC2 GPU worker 배포 템플릿](deploy/pc2/README.ko.md)을 먼저 사용합니다.
이 템플릿은 GPU `llama.cpp`를 Docker Compose로, secure worker를 systemd로
고정합니다.

PC2에서 repo를 받은 뒤 가장 작은 user-service 준비는 아래처럼 시작합니다.
token은 `.runtime/worker.env`에만 생성되고 화면에는 출력되지 않습니다.

```bash
PYTHONPATH=src python3 scripts/prepare_pc2_runtime.py \
  --repo-dir "$PWD" \
  --bind-host "<pc2-private-ip>" \
  --allowed-client "<pc1-private-ip>" \
  --generate-token \
  --with-example-registry

nano .runtime/worker.env
systemctl --user daemon-reload
systemctl --user enable --now pi-agent-worker.service
```

PC2에서 local LLM을 GPU로 띄우려면 `llama.cpp` CUDA 빌드나 CUDA server
컨테이너를 사용합니다. Docker NVIDIA runtime이 있는 서버에서는 아래처럼
loopback에만 바인딩합니다.

```bash
docker run -d --name pi-agent-llama-gpu --gpus all --network host \
  -v "$HOME/.cache/huggingface:/root/.cache/huggingface" \
  ghcr.io/ggml-org/llama.cpp:server-cuda \
  -hf unsloth/Qwen3.5-4B-GGUF:UD-Q4_K_XL \
  --host 127.0.0.1 --port 8080 \
  -c 2048 -ngl 99 --reasoning off --reasoning-budget 0 -n 512
```

native `llama-server`를 직접 쓸 때도 핵심은 `-ngl 99`처럼 GPU layer를
offload하는 것입니다. 아래 방식은 systemd 고정 전 임시 실행용입니다.

```bash
export PI_AGENT_WORKER_TOKEN='<random-session-token>'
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

PC1은 worker URL과 token만 알고 Web UI를 실행합니다.

```bash
export PI_WORKER_URL='http://<pc2-private-ip>:9000'
export PI_AGENT_WORKER_TOKEN='<same-random-session-token>'
export PI_AGENT_WEB_TOKEN='<web-session-token>'
export PI_WORKER_TIMEOUT_SECONDS=60

PYTHONPATH=src python3 scripts/run_web_demo.py --host 127.0.0.1 --port 8765
```

`PI_WORKER_TIMEOUT_SECONDS`는 PC1 Web UI가 PC2 worker 응답을 기다리는 시간입니다.
local LLM 첫 호출이 10초를 넘는 환경에서는 60초 정도로 두는 것이 안전합니다.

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

새 기능은 **PI Agent capability**로 붙입니다. capability는 PI Agent가 어디서든
같은 방식으로 호출할 수 있는 기능 단위입니다. 예를 들어 data preflight,
metric analysis, local LLM hypothesis proposal, report finalization을 모두
capability로 연결할 수 있습니다.

```text
CommandSpec
-> PI Agent capability / worker function
-> Sentinel + public release validator
-> PublicCard / PublicEventEnvelope / PublicReportCard
```

capability는 PC2에서 private data나 local LLM을 사용할 수 있지만, PC1으로는
검증된 public output만 반환해야 합니다. 자세한 작성 규칙은
[PI Agent capability 작성법](docs/pi_agent_capability_authoring.md)에
있습니다.

## 기본 패키지와 운영 연결

이 저장소에는 합성 예시와 안전한 기본 harness가 포함되어 있습니다. 실제
환자 데이터, 안저영상 training, 병원 내부 registry, 장기 artifact storage,
TLS/mTLS, 접근 정책, 감사 로그는 기관 환경에 맞게 PC2 capability와 운영 설정으로
연결해야 합니다.

이 시스템은 SOTA나 임상 성능을 주장하지 않습니다. 목표는 private data를 PC2에
두고, PC1에는 public-safe evidence와 report만 전달되는 구조를 안정적으로
확장해 가는 것입니다.

현재 source check는 `python3 -m unittest discover -s tests -v`와
`python3 scripts/check_plan_consistency.py`가 모두 통과해야 합니다. 테스트 개수는
기능 추가에 따라 바뀌므로 문서의 acceptance 기준으로 고정하지 않습니다.

## 문서 구조

| 문서 | 내용 |
| --- | --- |
| [docs/README.ko.md](docs/README.ko.md) | 한국어 문서 허브 |
| [docs/installation.ko.md](docs/installation.ko.md) | 설치 방법과 환경 준비 |
| [docs/usage.ko.md](docs/usage.ko.md) | CLI, Web UI, goal mode 사용법 |
| [docs/examples.ko.md](docs/examples.ko.md) | safe/blocked/data-analysis 예시 |
| [docs/two_machine_setup.ko.md](docs/two_machine_setup.ko.md) | 장비 분리 실행이 필요할 때의 절차 |
| [docs/coscientist_comparison.ko.md](docs/coscientist_comparison.ko.md) | 논문형 co-scientist와 이 프로젝트의 차이 |
| [docs/pi_agent_capability_authoring.md](docs/pi_agent_capability_authoring.md) | PI Agent capability 작성법 |
| [docs/pi_agent_frontend_contract.md](docs/pi_agent_frontend_contract.md) | React Web UI와 향후 AG-UI 연결 contract |
| [docs/maintenance_audit.md](docs/maintenance_audit.md) | publish 전 legacy cleanup과 maintenance audit |

architecture, threat model, audit, red-team 문서는 [docs/](docs/)에 함께
정리되어 있습니다.

## 저장소 구조

```text
src/pi_agent/
  addons/       PI Agent capability modules
  contracts/    public card/report validators
  goals/        durable goal store and approval logic
  llm/          llama.cpp backend
  remote/       PC1 remote worker client
  web/          Python API/static server and built React UI
  worker/       PC2 secure worker

frontend/       React/Vite PI Chat Console source
scripts/        runbooks, preflights, contract checks, validators
docs/           한국어/영어 문서, architecture, threat model, audit docs
examples/       synthetic manifests, metrics, public artifacts
tests/          stdlib unittest suite
deploy/pc2/     Linux PC2 GPU llama.cpp + secure worker deployment templates
```

## 안전 고지

이 저장소에는 합성 데이터만 포함되어 있습니다. 실제 환자 데이터, 실제
병원망, 임상 연구 workflow에 붙일 때는 transport security, access policy,
audit logging, privacy review, red-team 검증을 기관 정책에 맞게 적용해야
합니다.

실제 환자 데이터 연결 전에는 아래 조건을 만족해야 합니다.

- Web UI는 `PI_AGENT_WEB_TOKEN`이 설정된 token mode로 실행합니다.
- PC2 worker token은 demo마다 회전하고, PC1과 PC2 외부에 공유하지 않습니다.
- PC2 worker allowlist는 승인된 PC1 주소만 허용합니다.
- raw HTTP 숫자 IP 대신 SSH tunnel, TLS, 또는 mTLS 같은 transport 보호를 씁니다.
- public report에는 raw path, patient row, patient id, endpoint, token, raw
  model text가 없어야 합니다.

## License

현재 별도 license를 선택하지 않았습니다. 재사용과 재배포 조건을 정하기 전까지
private repository로 유지합니다.
