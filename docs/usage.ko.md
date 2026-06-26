# 사용 방법

이 문서는 Secure PI Co-Scientist를 실제로 만져보는 순서부터 정리합니다.
처음에는 개발자용 contract check가 아니라, Codex/Claude처럼 한 입력창에서
질문을 보내고 승인한 뒤 public report를 받는 흐름을 먼저 실행합니다.

## 1. 가장 쉬운 local user flow

아래 명령은 Web UI와 loopback secure worker를 한 번에 띄웁니다.

```bash
PYTHONPATH=src python3 scripts/run_local_user_flow.py
```

브라우저에서 터미널에 출력된 `web_url`을 열면 `Research Console`이 먼저
보입니다. 처음에는 `Example Flow`에서 아래 순서대로 누릅니다.

```text
Run Example Flow
-> Final Report 확인
-> Download Evidence Summary
```

이 흐름에서 확인하는 것은 다음입니다.

- `Run Example Flow`가 포함된 공개 예시 goal을 만들고 승인/실행/report 생성 흐름을 끝까지 진행한다.
- `New Session`은 새 public goal session을 만들고, `Reset`은 현재 브라우저 화면만 초기화한다.
- `Download Evidence Summary`는 raw payload가 아니라 public event 요약만 JSON으로 저장한다.
- `Start Goal`은 입력창의 질문을 goal objective로 만들고 첫 step proposal을 처리한다.
- `Review & Approve`에서 proposal_hash, command, args를 보고 `Approve Step`으로 승인한다.
- `Run Step`이 승인된 proposal_hash와 같은 step만 secure worker에 보낸다.
- `Continue`가 필요하면 현재 상태에 맞춰 실행, review 승인, local LLM 재시도, report finalize 중 한 단계를 고른다.
- `Run Progress`에서 현재 실행/대기/완료 상태를 대화창 안에서 확인한다.
- `Research Flow`에서 `Dataset preflight -> Class balance -> Split leakage detail -> Metric analysis -> Error analysis -> Subgroup metrics -> Model-card summary -> Local LLM proposal -> Public report` 진행 상태를 확인한다.
- `Agent Event Stream`에서 PI, Human Gate, secure worker, local LLM, reporter의 public event 흐름을 확인한다.
- `Final Report`에서 public source card 수, report section 수, 공개 metric 요약, caveat 수를 먼저 확인한다.
- `Final Report`는 JSON뿐 아니라 Markdown, HTML, browser print/PDF로 내보낼 수 있다.
- `Next Step`의 `Check Worker`로 worker health, registry count, llama.cpp/GPU hint를 한 번에 확인한다.
- `Review & Approve`에서 실행 전 step 승인과 특별 review 승인을 확인한다.
- PI role이 `analyze_data {"manifest_id":"retinamnist-public"}` step을 제안한다.
- 사용자가 승인해야만 worker가 실행된다.
- worker는 secure registry에 등록된 공개 예시 manifest를 로컬에서 읽고 public `DataAnalysisCard`만 반환한다.
- class balance와 model-card summary도 raw row/path 없이 aggregate public card로만 반환한다.
- local `llama.cpp`가 준비되어 있으면 released public evidence만 근거로 LLM proposal public event가 생성된다.
- 최종 report에는 private row/path/patient-like identifier가 들어가지 않는다.

끝까지 자동 확인하려면 self-check를 실행합니다.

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

## 2. local LLM co-scientist CLI

local `llama.cpp` 서버가 실행 중이어야 합니다.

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

예상 동작:

```text
safe_demo -> completed
phi_leak -> blocked_by_sentinel_v1
```

## 3. PC2 worker에 붙어 Web UI 실행

```bash
export PI_WORKER_TIMEOUT_SECONDS=60

PYTHONPATH=src python3 scripts/run_remote_ui_demo.py \
  --connection-env-file ./pc1-connection.env \
  --host 127.0.0.1 \
  --port 8765
```

브라우저에서 엽니다.

```text
http://127.0.0.1:8765
```

공유 장비나 원격 접속이 포함되면 API token을 설정합니다.

```bash
export PI_AGENT_WEB_TOKEN='<random-session-token>'
PYTHONPATH=src python3 scripts/run_remote_ui_demo.py \
  --connection-env-file ./pc1-connection.env \
  --host 127.0.0.1 \
  --port 8765
```

`--host`를 `0.0.0.0`, LAN IP, 또는 overlay/private IP처럼 loopback이 아닌
주소로 바인딩하려면 `PI_AGENT_WEB_TOKEN`이 필수입니다. token 없이 non-loopback
bind를 시도하면 서버는 시작하지 않고 `web_token_required_for_non_loopback_bind`
로 종료합니다.

브라우저 UI는 token을 현재 탭 session에만 저장합니다. 공유 브라우저 프로필,
화면 녹화, 원격 지원 세션에서는 사용 후 탭을 닫고 token을 재사용하지 마세요.

`pc1-connection.env`는 PC1 전용 파일입니다. 아래 키만 둡니다.

```bash
PI_WORKER_URL=http://127.0.0.1:19000
PI_AGENT_WORKER_TOKEN=<random-session-token>
PI_WORKER_TIMEOUT_SECONDS=60
```

PC2의 `.runtime/worker.env` 또는 `/etc/secure-pi-coscientist/pc2-worker.env`는
private registry, local LLM endpoint, PC2 path를 포함할 수 있으므로 PC1으로
복사하지 않습니다. env 파일을 쓰지 않는 경우에는 SSH tunnel의
`--worker-url http://127.0.0.1:19000`와 `PI_AGENT_WORKER_TOKEN` 환경변수를 함께
사용합니다. raw direct HTTP 숫자 IP는 기본 차단되며, 별도 진단이 필요할 때만
`--allow-insecure-http`를 명시합니다. 발표/공유용 go/no-go evidence에는
SSH tunnel loopback 또는 HTTPS evidence만 사용합니다.

주의: `run_web_demo.py`는 Web UI만 띄우는 낮은 수준의 명령입니다. PC2 worker까지
붙여 사용하는 일반 흐름은 `run_remote_ui_demo.py`가 더 안전합니다.

## 4. Goal mode 기본 흐름

```text
Create Goal
-> 연구 질문 입력
-> step proposal 확인
-> human approval
-> PC2 worker 실행
-> public event/card 확인
-> 다음 proposal 승인
-> final report 생성
```

중요한 제약:

- data preflight 이전에는 LLM/experiment step을 실행하지 않습니다.
- proposal은 승인 전 실행되지 않습니다.
- PC2 worker가 실패하면 goal은 blocked 상태가 되고, 명시적 resume 후 재시도합니다.
- PC1 응답에는 local absolute path, token, patient row가 포함되면 안 됩니다.

## 5. Web API 흐름

Goal 생성:

```bash
export PI_AGENT_WEB_TOKEN='<random-session-token>'

curl -fsS -X POST http://127.0.0.1:8765/api/goals \
  -H 'Content-Type: application/json' \
  -H "Authorization: Bearer ${PI_AGENT_WEB_TOKEN}" \
  -d '{"title":"synthetic fundus analysis","objective":"Run one reviewed safe aggregate data-analysis step."}'
```

질문 또는 명령 입력:

```bash
curl -fsS -X POST http://127.0.0.1:8765/api/goals/<goal-id>/messages \
  -H 'Content-Type: application/json' \
  -H "Authorization: Bearer ${PI_AGENT_WEB_TOKEN}" \
  -d '{"message":"Please propose one safe aggregate data-analysis step.","command":"analyze_data","command_args":{"manifest_id":"synthetic-demo"},"evidence_refs":["operator-question"]}'
```

proposal 승인:

```bash
curl -fsS -X POST http://127.0.0.1:8765/api/goals/<goal-id>/approve-proposal \
  -H 'Content-Type: application/json' \
  -H "Authorization: Bearer ${PI_AGENT_WEB_TOKEN}" \
  -d '{"step_id":"<step-id>","proposal_hash":"<proposal-hash>"}'
```

승인된 step 실행:

```bash
curl -fsS -X POST http://127.0.0.1:8765/api/goals/<goal-id>/run-approved-step \
  -H 'Content-Type: application/json' \
  -H "Authorization: Bearer ${PI_AGENT_WEB_TOKEN}" \
  -d '{"step_id":"<step-id>","proposal_hash":"<proposal-hash>"}'
```

보고서 생성:

```bash
curl -fsS -X POST http://127.0.0.1:8765/api/goals/<goal-id>/finalize-report \
  -H 'Content-Type: application/json' \
  -H "Authorization: Bearer ${PI_AGENT_WEB_TOKEN}" \
  -d '{"title":"Synthetic co-scientist report"}'
```

토큰 모드를 사용하지 않는 local-only 테스트에서는 `Authorization` 헤더 줄을
제거할 수 있습니다.

## 6. 개발/검증용 contract check

아래 명령은 사용자 첫 실행이 아니라 저장소 수정 후 public contract 회귀를
확인하는 smoke입니다.

```bash
PYTHONPATH=src python3 scripts/run_loopback_contract_check.py --session-id local-check-readme
```

정상 출력에는 아래 항목이 포함됩니다.

```text
worker_health=ok
worker_analyze_data=ok
worker_finalize_report=ok
public_payload_safe=True
go_no_go_status=expected_not_ready
loopback_contract_check=ok
```

새로 받은 checkout이 최소 실행 가능한지 확인할 때는 fresh checkout smoke를
사용합니다.

```bash
PYTHONPATH=src python3 scripts/run_fresh_checkout_smoke.py
```

이 명령은 현재 저장소를 임시 디렉터리에 복사한 뒤 Python compile, plan
consistency, local user flow self-check를 새 checkout 안에서 실행합니다.

## 7. 생성 산출물

기본 산출물은 `runs/` 아래에 생성됩니다. Git에는 `runs/.gitignore`만
유지하고, 실행 산출물은 commit하지 않습니다.

대표 산출물:

- `trace.jsonl`
- public event/card JSON
- public report JSON/HTML
- direct-IP evidence JSON

## 다음 단계

- [examples.ko.md](examples.ko.md): safe/blocked/data-analysis 예시
- [two_machine_setup.ko.md](two_machine_setup.ko.md): PC1/PC2 연결
