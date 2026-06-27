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
    <a href="https://github.com/RURUGURU/secure-pi-coscientist/actions/workflows/ci.yml"><img alt="CI" src="https://img.shields.io/github/actions/workflow/status/RURUGURU/secure-pi-coscientist/ci.yml?branch=main&label=CI&style=for-the-badge"></a>
  </p>

  <p>
    <img alt="Data" src="https://img.shields.io/badge/Data-synthetic%20only-555555?style=flat-square">
    <img alt="Network" src="https://img.shields.io/badge/Network-direct%20numeric%20IP-2F6FED?style=flat-square">
    <img alt="Security" src="https://img.shields.io/badge/Security-public%20release%20validator-B42318?style=flat-square">
    <img alt="License" src="https://img.shields.io/badge/License-Apache%202.0-blue?style=flat-square">
    <img alt="Visibility" src="https://img.shields.io/badge/GitHub-private-lightgrey?style=flat-square">
  </p>
</div>

---

## 무엇인가

**Secure PI Co-Scientist**는 병원/연구실 내부망을 위한 local LLM 기반
secure co-scientist 실행 환경입니다.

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

아래 화면은 Web UI에서 포함된 공개 예시 goal을 만들고, approval gate를 거쳐
data preflight, class balance, split leakage detail, metric analysis, error analysis,
subgroup metrics, model-card summary, local LLM proposal, public report를
확인하는 흐름입니다. 마지막 화면에서는 raw LLM 출력이 아니라 release validator를
통과한 public event만 표시됩니다.

최신 operator console 화면:

<img src="docs/assets/screenshots/secure-pi-console-overview-short.png" alt="Secure PI Co-Scientist operator console first viewport with chat, event stream, approval queue, and guided flow" width="100%">

모바일 operator console:

<img src="docs/assets/screenshots/secure-pi-console-mobile-short.png" alt="Secure PI Co-Scientist mobile operator console first viewport" width="360">

Worker readiness panel:

<img src="docs/assets/screenshots/secure-pi-pc2-readiness-short.png" alt="Secure PI Co-Scientist worker readiness panel with worker, registry, llama.cpp, and GPU status" width="420">

Final public report panel:

<img src="docs/assets/screenshots/secure-pi-final-report-short.png" alt="Secure PI Co-Scientist final public report panel with source cards, sections, metrics, caveats, and export controls" width="420">

README용 짧은 캡처를 다시 만들 때는 Web UI가 떠 있는 상태에서 아래 명령을
사용합니다. 이 명령은 full-page 캡처가 아니라 고정 viewport/패널 clip만
갱신합니다.

```bash
cd frontend
PI_AGENT_UI_URL=http://127.0.0.1:8765 npm run capture:docs
```

`secure-pi-final-report-short.png`는 실제 final report가 표시될 때만
갱신됩니다. local LLM이 준비되지 않아 대기 상태인 경우에는 실패하도록 두어,
README가 성공 화면처럼 오해되는 캡처로 바뀌지 않게 합니다.

`Final Report` 패널은 public source card 수, report section 수, 공개 metric 요약,
caveat 수를 먼저 보여줍니다. 이 값들은 worker가 release validator를 통과해
반환한 public report section에서만 계산됩니다. 보고서는 JSON, Markdown, HTML,
browser print/PDF 형태로 내보낼 수 있습니다.

디자인 콘셉트는 [operator-console-concept.png](docs/assets/design/operator-console-concept.png)에 보관했습니다.

`Next Step` 패널은 현재 연결 상태와 goal phase를 보고 다음에 해야 할
작업을 직접 보여줍니다. PC2 worker URL이나 token은 화면에 표시하지 않고,
`loopback`, `private_overlay_ipv4`, `remote_worker` 같은 분류만 표시합니다.
`Check Worker` 버튼은 worker health, registry count, llama.cpp/GPU hint를 raw
endpoint 없이 확인합니다.

## 3분 실행

처음에는 실제 환자 데이터나 병원 registry를 붙이지 않습니다. 포함된 공개
예시 manifest로 Web UI, goal, approval, secure worker, public
report 흐름을 한 번에 확인합니다.

```bash
git clone https://github.com/RURUGURU/secure-pi-coscientist.git
cd secure-pi-coscientist

PYTHONPATH=src python3 scripts/run_local_user_flow.py
```

터미널에 `web_url=http://127.0.0.1:8765`가 표시되면 브라우저로 엽니다. 첫
화면에서 가장 짧은 흐름은 아래입니다.

```text
Run Example Flow
-> Final Report 확인
-> Download Evidence Summary
```

이 버튼 하나가 공개 예시 goal을 만들고, approval gate, worker 실행, released
evidence 기반 LLM proposal, final report 생성을 같은 UI 흐름 안에서 끝까지
진행합니다. 각 단계를 직접 보고 싶으면 `New Session`을 누른 뒤
`Start Goal`, `Approve Step`, `Run Step`, `Continue`
를 순서대로 사용합니다.

사용자가 실제로 보는 흐름은 CLI 테스트가 아니라 아래 루프입니다.

```text
연구 질문 입력
-> PI가 안전한 step 제안
-> Human approval
-> secure worker가 data analysis/local LLM 실행
-> Sentinel/public release validator 통과
-> public report 검토 및 export
```

local `llama.cpp`가 아직 준비되지 않았으면 LLM 단계는 `waiting_for_llm`으로
표시됩니다. 이 상태도 data-analysis와 public report 흐름을 확인하는 데는
정상입니다.

## local LLM 연결 확인

local LLM까지 포함한 co-scientist loop를 확인하려면 PC2 역할에서 `llama.cpp`를
먼저 loopback으로 띄웁니다.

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

의도한 결과는 `safe_demo -> completed`, `phi_leak -> blocked_by_sentinel_v1`입니다.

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

## 선택: 역할을 두 장비로 나누어 실행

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
  --allowed-client "<pc2-private-ip>" \
  --python-path "$(command -v python3)" \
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
  --restart unless-stopped \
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

재부팅 전에 자동 복구 조건만 public-safe하게 확인하려면 PC2에서 아래를 실행합니다.
이 명령은 token, private path, 로그인 사용자명을 출력하지 않고 상태와 세션 수만
남깁니다.

```bash
PYTHONPATH=src python3 scripts/check_pc2_reboot_recovery.py \
  --session-id demo-reboot-check \
  --evidence-out runs/direct_ip_check/pc2_reboot_readiness.json
```

실제 재부팅 직전에는 다른 사용자의 세션을 끊지 않도록 더 엄격하게 확인합니다.

```bash
PYTHONPATH=src python3 scripts/check_pc2_reboot_recovery.py \
  --session-id demo-reboot-check \
  --fail-on-active-logins
```

`pc2_reboot_recovery=ok`이면 worker user service, user linger, GPU LLM container
restart policy가 재부팅 복구 가능한 상태입니다. 실제 재부팅 가능 여부는 별도
`reboot_safety=ready`를 확인합니다. `reboot_safety=not_ready`이면 다른 login
session이 남아 있으므로 재부팅하지 않습니다.

재부팅 또는 maintenance window가 끝난 뒤 PC1에서는 아래 한 명령으로 remote UI
preflight, worker data-analysis/report contract, local LLM proposal을 다시 확인할
수 있습니다.

```bash
PYTHONPATH=src python3 scripts/run_post_reboot_worker_smoke.py \
  --connection-env-file ./pc1-connection.env \
  --session-id post-reboot-smoke
```

PC1에 `PI_AGENT_WORKER_TOKEN`이 이미 설정되어 있으면 env-file 없이
SSH tunnel의 `--worker-url http://127.0.0.1:19000` 또는 HTTPS endpoint로도
실행할 수 있습니다. non-loopback plain HTTP 숫자 IP는 release gate에서
통과시키지 않습니다. 꼭 필요한 경우에만 별도 진단 명령에서
`--allow-insecure-http`를 사용하고, 발표/공유용 evidence에는 쓰지 않습니다.

정상 출력에는 `remote_ui_demo_check=ok`, `worker_finalize_report=ok`,
`worker_llm_propose=ok`, `post_reboot_worker_smoke=ok`가 포함됩니다. local LLM이
아직 올라오지 않은 상태라면 `worker_llm_propose=waiting_for_llm`으로 보이며,
이때는 PC2의 `llama.cpp` health를 먼저 복구합니다.

PC1은 worker URL과 token만 알고 Web UI를 실행합니다. PC2의
`.runtime/worker.env` 또는 `/etc/secure-pi-coscientist/pc2-worker.env`를 PC1으로
복사하지 않습니다. PC1에는 아래처럼 최소 연결 정보만 담은 `pc1-connection.env`를
따로 만듭니다.

```bash
umask 077
cat > pc1-connection.env <<'EOF'
PI_WORKER_URL=http://127.0.0.1:19000
PI_AGENT_WORKER_TOKEN=<random-session-token>
PI_WORKER_TIMEOUT_SECONDS=60
PI_WORKER_IDENTITY_HOST=<pc2-private-ip>
PI_WORKER_IDENTITY_PORT=9000
EOF

export PI_AGENT_WEB_TOKEN='<web-session-token>'

PYTHONPATH=src python3 scripts/run_remote_ui_demo.py \
  --connection-env-file ./pc1-connection.env \
  --host 127.0.0.1 \
  --port 8765
```

`PI_WORKER_TIMEOUT_SECONDS`는 PC1 Web UI가 PC2 worker 응답을 기다리는 시간입니다.
local LLM 첫 호출이 10초를 넘는 환경에서는 60초 정도로 두는 것이 안전합니다.
env 파일을 쓰지 않는 경우에는 `--worker-url http://127.0.0.1:19000`와
`PI_AGENT_WORKER_TOKEN` 환경변수를 함께 사용합니다. SSH tunnel은 PC2의 bind IP로
다시 접속하므로 PC2 worker allowlist에는 PC1 IP와 PC2 bind IP를 모두 넣습니다.
raw direct HTTP 숫자 IP는 개발 진단 전용이며 최종 go/no-go evidence로 쓰지
않습니다.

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

frontend/       React/Vite Research Console source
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

[Apache License 2.0](LICENSE)로 배포합니다. 특허(patent) 보호 조항을 포함한
허용적 라이선스라, 병원/연구실 환경에서 안전하게 재사용하고 기여할 수 있습니다.
번들/의존 제3자 구성요소 고지는 [NOTICE](NOTICE)를 참고하세요.

> 저장소는 공개 준비 항목(보안 검토 후속 조치)이 마무리될 때까지 private으로
> 유지합니다.
