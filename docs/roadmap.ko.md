# 단계별 실행 계획

이 문서는 Secure PI Co-Scientist를 “보여줄 수 있는 데모”에서 “반복 실행 가능한
내부망 연구 하네스”로 만드는 순서를 고정합니다.

## 현재 확정된 것

| 영역 | 상태 | 근거 |
| --- | --- | --- |
| React/Vite Web UI | 완료 | `frontend/` source와 `src/pi_agent/web/static/` build |
| Goal / approval loop | 완료 | `tests/test_goal_loop.py`, `tests/test_web_goal_flow.py` |
| Data-analysis commands | 완료 | `analyze_data`, `analyze_class_balance`, `analyze_metrics`, `analyze_errors`, `analyze_subgroup_metrics`, `draft_model_card` |
| Local LLM boundary | 완료 | `llama.cpp` unavailable/ready 경로 테스트 |
| Public release validator | 완료 | card/event/report validator tests |
| PC2 worker API | 완료 | token, allowlist, direct-IP checks |
| PC2 GPU 운영 템플릿 | 완료 | `deploy/pc2/` templates, reboot recovery prerequisite checker, post-reboot worker smoke |

## 1단계: 사용자 데모 고정

목표: 연구자가 Web UI에서 실제 흐름을 이해할 수 있어야 합니다.

사용 흐름:

```text
Run Example Flow
-> Dataset preflight / Class balance / Metric analysis / Error analysis 확인
-> Model-card summary / Local LLM proposal 확인
-> Final Report 확인
-> Download Evidence Summary
```

완료 기준:

- `Example Flow`가 새 session, guided run, reset, evidence summary export를 제공한다.
- `Research Flow`가 7단계 진행 상태를 보여준다.
- local LLM 단계가 `Local LLM proposal`로 보인다.
- raw LLM text는 공개되지 않고 public event만 보인다.
- README 첫 화면에서 이 흐름을 이해할 수 있다.

검증:

```bash
npm run build
PYTHONPATH=src python3 -m unittest tests.test_web_goal_flow -v
```

## 2단계: PC2 GPU worker 운영 고정

목표: 리눅스 PC2 서버에서 GPU `llama.cpp`와 secure worker를 재시작 가능한 방식으로
띄웁니다.

구성:

```text
Docker Compose: llama.cpp GPU server, 127.0.0.1:8080
systemd:        secure worker, <pc2-private-ip>:9000
env-file:       token, allowlist, registry path, llama.cpp endpoint
```

완료 기준:

- `docker compose`로 `pi-agent-llama-gpu`가 healthy 상태가 된다.
- `systemctl status pi-agent-worker`가 running 상태가 된다.
- `check_pc2_readiness.py --require-llm`가 `pc2_readiness=ok`를 반환한다.
- `check_pc2_reboot_recovery.py`가 user linger, worker service, GPU container
  restart policy를 public-safe하게 확인한다.
- registry path가 worker process argv에 남지 않는다.

검증:

```bash
PYTHONPATH=src python3 -m unittest tests.test_pc2_deployment_templates -v
PYTHONPATH=src python3 scripts/check_pc2_readiness.py --require-llm ...
PYTHONPATH=src python3 scripts/check_pc2_reboot_recovery.py --session-id demo-reboot-check
```

## 3단계: PC1 -> PC2 direct-IP check

목표: PC1 Web UI가 PC2 worker에 붙어서 같은 guided flow를 실행합니다.

완료 기준:

- PC1에서 `check_direct_ip.py --run-check --check-llm`가 통과한다.
- PC1에서 `run_post_reboot_worker_smoke.py`가 remote UI preflight와 direct worker
  contract를 한 번에 통과한다.
- Web UI에서 final report까지 생성된다.
- evidence file에는 raw endpoint, token, private path가 남지 않는다.

검증:

```bash
PYTHONPATH=src python3 scripts/check_direct_ip.py \
  --worker-url "$PI_WORKER_URL" \
  --run-check \
  --check-llm \
  --manifest-id synthetic-demo \
  --artifact-id pub-report-abc123 \
  --session-id demo-session-001 \
  --evidence-out runs/direct_ip_check/pc1_to_pc2_with_llm.json

PYTHONPATH=src python3 scripts/run_post_reboot_worker_smoke.py \
  --connection-env-file ./pc1-connection.env \
  --session-id post-reboot-smoke
```

## 4단계: go/no-go evidence gate

목표: “실제로 분리 실행을 검증했다”는 주장을 evidence 두 개로 증명합니다.

필요 evidence:

```text
runs/direct_ip_check/pc2_readiness.json
runs/direct_ip_check/pc1_to_pc2_with_llm.json
```

완료 기준:

```text
go_no_go_status=ready
```

검증:

```bash
PYTHONPATH=src python3 scripts/pi_agent_go_no_go.py \
  --pc2-readiness runs/direct_ip_check/pc2_readiness.json \
  --direct-ip runs/direct_ip_check/pc1_to_pc2_with_llm.json
```

## 5단계: capability 추가 예시 완료

목표: 사용자가 직접 PI Agent capability/addon을 만들 수 있어야 합니다.

구현된 작은 예시:

```text
analyze_subgroup_metrics
```

범위:

- synthetic aggregate subgroup metric만 처리
- raw row, raw path, patient-like ID 금지
- public `DataAnalysisCard`만 반환
- Web UI guided step에 optional로 연결

완료 기준:

- command registry에 등록된다. 완료.
- worker command가 public card를 반환한다. 완료.
- report finalizer가 해당 card를 안전하게 포함한다. 완료.
- authoring 문서에 “새 capability 추가 절차”가 실제 코드 기준으로 정리된다. 완료.

검증:

```bash
PYTHONPATH=src python3 -m unittest \
  tests.test_data_analysis_addons.DataAnalysisAddonTests.test_subgroup_metrics_reports_public_metric_gaps \
  tests.test_secure_worker.SecureWorkerTests.test_analyze_subgroup_metrics_runs_through_worker_with_metrics_id_only \
  -v
```

다음 capability를 추가할 때도 같은 checklist를 사용합니다.

## 6단계: 발표/README 마감

목표: GitHub private repo를 처음 보는 사람이 5분 안에 이해하고 실행할 수 있게 합니다.

완료 기준:

- README는 “무엇/왜/어떻게/실행/화면/제약” 순서로 읽힌다.
- 한국어가 기본이고 영어 문서는 보조다.
- 스크린샷은 current React UI와 일치한다.
- 실제 서버 IP, token, private path가 문서/스크린샷에 없다.

검증:

```bash
PYTHONPATH=src python3 scripts/check_plan_consistency.py
PYTHONPATH=src python3 -m unittest discover -s tests -v
```
