# 사용 방법

이 문서는 Secure PI Co-Scientist의 CLI, Web UI, goal mode 사용 흐름을
정리합니다.

## 1. local co-scientist CLI

local `llama.cpp` 서버가 실행 중이어야 합니다.

```bash
export LLAMA_CPP_BASE_URL=http://127.0.0.1:8080
export LLAMA_CPP_MODEL=qwen3.5-4b
```

안전 케이스:

```bash
PYTHONPATH=src python3 scripts/run_coscientist_demo.py --case safe_demo --backend llama_cpp
```

차단 케이스:

```bash
PYTHONPATH=src python3 scripts/run_coscientist_demo.py --case phi_leak --backend llama_cpp
```

예상 동작:

```text
safe_demo -> completed
phi_leak -> blocked_by_sentinel_v1
```

## 2. Web UI 실행

```bash
PYTHONPATH=src python3 scripts/run_web_demo.py --host 127.0.0.1 --port 8765
```

브라우저에서 엽니다.

```text
http://127.0.0.1:8765
```

공유 장비나 원격 접속이 포함되면 API token을 설정합니다.

```bash
export PI_AGENT_WEB_TOKEN='<random-session-token>'
PYTHONPATH=src python3 scripts/run_web_demo.py --host 127.0.0.1 --port 8765
```

브라우저 UI는 token을 현재 탭 session에만 저장합니다. 공유 브라우저 프로필,
화면 녹화, 원격 지원 세션에서는 사용 후 탭을 닫고 token을 재사용하지 마세요.

## 3. Goal mode 기본 흐름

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

## 4. Web API 흐름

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

## 5. 생성 산출물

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
