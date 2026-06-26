# PI Agent Frontend Contract

이 문서는 React Web UI 또는 다른 operator console이 Secure PI Co-Scientist
backend에 붙을 때 의존해야 하는 안정 계약을 정리한다.

핵심 결정은 하나다. 사용자 화면은 `goal/event API`를 기준으로 만든다.
`/api/run`과 `/api/trace/{trace_id}`는 기존 CLI 흐름을 확인하기 위한
compatibility API이며, 기본값에서는 꺼져 있다. 필요할 때만
`PI_AGENT_ENABLE_COMPAT_API=1`로 켜고, 새 사용자 UI의 중심 계약으로 쓰지
않는다.

## 왜 필요한가

co-scientist 형태의 UI는 단순 채팅창이 아니다. 사용자는 연구 목표를 만들고,
PI가 제안한 step을 보고, 실행 전에 승인하고, secure worker가 반환한 public
card를 검토하고, 마지막 report를 확인한다.

따라서 화면은 아래 상태를 안정적으로 다뤄야 한다.

- goal 생성과 지속 상태
- step proposal과 `proposal_hash`
- human approval required 상태
- secure worker 실행 결과
- Sentinel/public release gate 결과
- final public report

## Stable API

현재 안정 계약은 `GET /api/frontend-contract`에서도 JSON으로 제공된다.

| Path | UI 역할 |
| --- | --- |
| `GET /api/health` | backend 상태와 raw 값 없는 worker readiness 확인 |
| `GET /api/worker/check` | PC2 worker health, registry count, local LLM/GPU hint 확인 |
| `GET /api/frontend-contract` | UI가 의존할 public contract 확인 |
| `POST /api/goals` | 새 연구 goal 생성 |
| `GET /api/goals/{goal_id}/events?cursor={seq}` | append-only event 읽기 |
| `POST /api/goals/{goal_id}/messages` | 사용자 메시지를 step proposal로 변환 |
| `POST /api/goals/{goal_id}/approve-proposal` | 제안된 step 승인 |
| `POST /api/goals/{goal_id}/run-approved-step` | 승인된 step 실행 |
| `POST /api/goals/{goal_id}/acknowledge-data-review` | review가 필요한 public card 확인 |
| `POST /api/goals/{goal_id}/finalize-report` | public report 생성 |
| `POST /api/goals/{goal_id}/resume` | 중단된 goal 재개 |

## Compatibility API

아래 경로는 남겨 두되, 기본 비활성화 상태이며 새 화면의 핵심 흐름으로 쓰지
않는다.

| Path | 용도 |
| --- | --- |
| `POST /api/run` | 기존 `safe_demo` / `phi_leak` CLI loop와 같은 흐름 확인 |
| `GET /api/trace/{trace_id}` | 기존 trace artifact 확인 |

이 둘은 trace 기반 확인에는 유용하지만, 사용자가 보는 Research Console은
goal/event 흐름을 기준으로 움직여야 한다.

```bash
export PI_AGENT_ENABLE_COMPAT_API=1
PYTHONPATH=src python3 scripts/run_web_demo.py --host 127.0.0.1 --port 8765
```

## Event Model

프론트엔드는 event를 append-only message로 렌더링한다. 현재는 cursor polling을
사용한다. event contract의 단일 구현 소스는
`src/pi_agent/contracts/events.py`이고, 런타임에서는
`GET /api/frontend-contract`의 `event_contract.version =
pi_agent_goal_events.v1`로 노출된다.

| Event type | Required public payload keys |
| --- | --- |
| `goal_created` | `title`, `objective` |
| `step_proposed` | `step_id`, `command`, `command_args`, `evidence_refs`, `normalized_args_hash`, `proposal_hash`, `summary`, `expires_at_unix` |
| `human_approval_required` | `step_id`, `proposal_hash` |
| `proposal_approved` | `step_id`, `proposal_hash` |
| `step_started` | `step_id` |
| `step_result_card` | `step_id`, `worker_status`, `command`, `public_output_type`, `public_card` |
| `data_preflight_review_acknowledged` | `preflight_event_id`, `preflight_status`, `reason` |
| `llm_public_event` | `step_id`, `command`, `public_event`, `evidence_refs` |
| `llm_unavailable` | `step_id`, `command`, `worker_status` |
| `insufficient_evidence` | `reason` |
| `release_validation_failed` | `reason` |
| `worker_unavailable` | `reason` |
| `worker_protocol_error` | `reason` |
| `worker_step_failed` | `reason` |
| `worker_step_blocked` | `reason` |
| `final_report_ready` | `worker_status`, `command`, `public_output_type`, `public_report` |
| `final_report_failed` | `reason` |
| `goal_resumed` | `target_phase`, `reason`, `previous_blocked_reason` |

나중에 streaming UI가 필요하면 이 event stream을 SSE 또는 AG-UI adapter로
감싸면 된다. backend의 기본 의미는 event type과 public payload가 소유한다.

## Runtime Health

`GET /api/health`는 화면에서 다음 작업을 안내하기 위한 runtime readiness를
반환한다. 이 값은 raw worker URL, token, LLM URL을 포함하지 않는다.

| Key | 의미 |
| --- | --- |
| `worker_configured` | `PI_WORKER_URL`과 `PI_AGENT_WORKER_TOKEN`이 모두 있는지 |
| `worker_url_configured` | worker URL 설정 여부만 표시 |
| `worker_auth_configured` | worker token 설정 여부만 표시 |
| `worker_endpoint_kind` | `loopback`, `private_ipv4`, `private_overlay_ipv4`, `hostname`, `public_ip` 같은 분류 |
| `run_mode` | `remote_worker` 또는 `local_api_only` |

## Approval Contract

실행 가능한 step은 항상 다음 순서를 따른다.

```text
message
-> step_proposed
-> human_approval_required
-> approve-proposal with proposal_hash
-> run-approved-step
-> public result event
```

UI는 `proposal_hash`를 숨기면 안 된다. 사용자가 승인한 step과 실제 실행 step이
같다는 것을 backend가 검증하는 값이기 때문이다.

## Privacy Boundary

프론트엔드가 받아도 되는 값:

- goal metadata
- proposal hash
- public event
- public `DataAnalysisCard`
- public report

프론트엔드가 받으면 안 되는 값:

- private file path
- patient row
- worker token
- LLM server URL
- raw registry artifact

이 규칙은 local Web UI, React UI, direct numeric-IP 실행 모두에서 동일하다.

## Frontend Stack Decision

| 선택지 | 상태 | 판단 |
| --- | --- | --- |
| React/Vite operator console | 현재 구현 | 대화창, goal review, approval queue, public report review를 담당하는 기본 UI |
| Python stdlib API/static server | 현재 구현 | build된 React app과 goal/event API를 서빙 |
| `assistant-ui` | 향후 선택 | 외부 React 채팅 component library가 필요할 때 검토 |
| `AG-UI` event bridge | 향후 선택 | agent와 frontend 사이 event protocol이 필요할 때 adapter로 추가 |
| `CopilotKit` + `AG-UI` | 향후 선택 | React에서 human-in-the-loop agent UX를 더 크게 만들 때 검토 |
| Pi coding-agent extension | 대상 아님 | Python secure worker harness가 아니라 Pi coding-agent 생태계 확장 지점 |

현재 repository는 `frontend/`의 React/Vite source를 build해서
`src/pi_agent/web/static/`에 넣고, Python stdlib server가 그 build 결과를
서빙한다. 새 프론트엔드 컴포넌트를 만들 때도 `/api/frontend-contract`와
goal/event API를 먼저 맞춘 뒤 대화창/승인 큐/리포트 패널을 교체한다.

```bash
cd frontend
npm install
npm run build
```

## Verification

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
PYTHONPATH=src python3 scripts/check_plan_consistency.py
```

Web API contract만 빠르게 확인하려면:

```bash
PYTHONPATH=src python3 scripts/run_web_demo.py --host 127.0.0.1 --port 8765
curl -fsS http://127.0.0.1:8765/api/frontend-contract
```
