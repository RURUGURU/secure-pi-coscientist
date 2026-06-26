# Secure PI Co-Scientist 한국어 문서 허브

이 저장소의 기본 문서는 한국어입니다. root [README.md](../README.md)는
프로젝트 소개, 구성도, 전체 흐름을 보여주고, 세부 실행 절차는 아래 문서로
분리되어 있습니다.

## 먼저 볼 문서

| 순서 | 문서 | 목적 |
| --- | --- | --- |
| 1 | [installation.ko.md](installation.ko.md) | Python, llama.cpp, 환경 변수 준비 |
| 2 | [usage.ko.md](usage.ko.md) | 사용자용 local flow, Web UI, goal mode 사용 |
| 3 | [examples.ko.md](examples.ko.md) | safe/blocked/data-analysis 예시 |
| 4 | [two_machine_setup.ko.md](two_machine_setup.ko.md) | 선택적 PC1/PC2 direct-IP 연결 |
| 5 | [coscientist_comparison.ko.md](coscientist_comparison.ko.md) | 논문형 co-scientist와 이 시스템의 차이 |
| 6 | [verification_report.md](verification_report.md) | 검증 범위와 필요한 evidence |
| 7 | [../deploy/pc2/README.ko.md](../deploy/pc2/README.ko.md) | 리눅스 PC2 GPU llama.cpp + worker 운영 템플릿 |
| 8 | [demo_checkpoint_2026-06-26.ko.md](demo_checkpoint_2026-06-26.ko.md) | private demo checkpoint에서 확인한 실행 상태 |
| 9 | [roadmap.ko.md](roadmap.ko.md) | 남은 작업과 단계별 완료 기준 |

## 처음 실행

사용자가 처음 확인할 흐름은 Web UI와 loopback secure worker를 함께 띄우는
local user flow입니다.

```bash
PYTHONPATH=src python3 scripts/run_local_user_flow.py
```

브라우저에서 출력된 `web_url`을 열면 `PI Chat Console`이 먼저 보입니다.
처음에는 포함된 공개 RetinaMNIST 질문으로 `Demo Mode`를 실행합니다.

최신 첫 화면 캡처:
[secure-pi-console-overview-short.png](assets/screenshots/secure-pi-console-overview-short.png)

모바일 첫 화면 캡처:
[secure-pi-console-mobile-short.png](assets/screenshots/secure-pi-console-mobile-short.png)

PC2 readiness 패널:
[secure-pi-pc2-readiness-short.png](assets/screenshots/secure-pi-pc2-readiness-short.png)

Final public report 패널:
[secure-pi-final-report-short.png](assets/screenshots/secure-pi-final-report-short.png)

README용 짧은 캡처를 갱신할 때는 Web UI를 먼저 띄운 뒤 아래 명령을 사용합니다.
이 명령은 긴 full-page 캡처가 아니라 고정 viewport와 필요한 패널 영역만 저장합니다.

```bash
cd frontend
PI_AGENT_UI_URL=http://127.0.0.1:8765 npm run capture:docs
```

Final report 캡처는 실제 report가 표시될 때만 갱신됩니다. local LLM이 준비되지
않은 상태를 성공 화면처럼 저장하지 않기 위한 의도적인 제한입니다.

```text
Run Guided Demo
-> Final Report 확인
-> Download Evidence Summary
```

`Guided Flow`는 `Dataset preflight -> Class balance -> Split leakage detail ->
Metric analysis -> Error analysis -> Model-card summary -> Local GPU LLM proposal -> Public report`
순서를 보여줍니다. `Agent Event Stream`은
PI, Human Gate, secure worker, local LLM, reporter의 public event를 대화처럼
보여줍니다. `Approval Queue`는 실행 전 step 승인과 특별 review 승인을 분리해서
보여줍니다. 각 단계를 직접 보고 싶으면 `New Demo Session` 이후
`Start Goal Session`, `Approve proposal`, `Run approved step`, `Auto Continue`
를 순서대로 사용할 수 있습니다.

`python3 -m unittest`와 `run_loopback_contract_check.py`는 사용자 첫 실행이
아니라 개발/검증용 명령입니다.

## 핵심 구조

```text
PC1 PI role: Web UI, goal session, human approval, report review
PC2 secure worker: private registry, local llama.cpp, data analysis, Sentinel, public release gate
```

PC1은 private path나 patient row를 받지 않습니다. PC2는 PC1이 보낸
`manifest_id`, `artifact_id`, `evidence_ref`를 내부 registry에서 해석하고,
공개 가능한 card/event/report만 반환합니다.

LLM step은 PC1이 쓴 임의 텍스트를 그대로 받지 않습니다. PC1 goal store가
이미 release된 public evidence를 `pi_agent_public_harness.v1` bundle로
다시 만들고, PC2 worker는 그 bundle만 local `llama.cpp` prompt에 넣습니다.

## 현재 구현 상태

| 기능 | 상태 |
| --- | --- |
| local co-scientist CLI loop | 구현 |
| React/Vite Web UI와 goal API | 구현 |
| persistent goal mode | 구현 |
| human approval gate | 구현 |
| PC2 secure worker | 구현 |
| direct numeric-IP PC1/PC2 검증 스크립트 | 구현 |
| loopback worker/client/report 계약 검증 | 구현 |
| PC2 재부팅 복구 전제조건 검사 | 구현 |
| PC1 post-reboot worker smoke runner | 구현 |
| local `llama.cpp` backend boundary | 구현 |
| PI Agent capability 실행 구조 | 구현 |
| Sentinel/public release validator | 구현 |
| evidence validator와 go/no-go gate | 구현 |
| public harness evidence envelope | 구현 |
| regression suite | source validation command가 `OK`여야 함 |

## 최신 검증 결과

```bash
python3 -m pip install -e .
python3 -m unittest discover -s tests -v
python3 scripts/check_plan_consistency.py
python3 scripts/run_fresh_checkout_smoke.py
```

설치 없이 source checkout만 확인할 때는 아래처럼 실행합니다.

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
PYTHONPATH=src python3 scripts/check_plan_consistency.py
PYTHONPATH=src python3 scripts/run_fresh_checkout_smoke.py
```

현재 소스 검증 기준은 위 명령이 `OK`로 종료되는 것입니다. 테스트 개수와 실행
시간은 기능 추가와 장비 부하에 따라 달라지므로 문서의 acceptance 기준에 포함하지
않습니다.

## 참고 문서

- [architecture.md](architecture.md): 전체 구조
- [implementation_plan.md](implementation_plan.md): 구현 단계와 범위
- [roadmap.ko.md](roadmap.ko.md): 남은 작업과 단계별 완료 기준
- [demo_checkpoint_2026-06-26.ko.md](demo_checkpoint_2026-06-26.ko.md): private demo checkpoint 검증 상태
- [direct_ip_access.md](direct_ip_access.md): 상세 direct-IP runbook
- [../deploy/pc2/README.ko.md](../deploy/pc2/README.ko.md): PC2 GPU/server 운영 템플릿
- [coscientist_comparison.ko.md](coscientist_comparison.ko.md): 외부 co-scientist 대비 범위
- [pi_agent_capability_authoring.md](pi_agent_capability_authoring.md): PI Agent capability 작성법
- [pi_agent_frontend_contract.md](pi_agent_frontend_contract.md): React Web UI와 향후 AG-UI 연결 contract
- [pi_agent_goal_state_machine.md](pi_agent_goal_state_machine.md): goal 상태 전이
- [pi_agent_data_analysis_loop.md](pi_agent_data_analysis_loop.md): data-analysis loop
- [pi_agent_threat_model.md](pi_agent_threat_model.md): threat model
- [maintenance_audit.md](maintenance_audit.md): publish 전 legacy cleanup과 maintenance audit
- [pi_agent_acceptance_audit.md](pi_agent_acceptance_audit.md): acceptance audit
- [github_publish_checklist.md](github_publish_checklist.md): private GitHub checklist

## 범위 제한

이 저장소의 기본 예시는 합성 데이터로 구성되어 있습니다. 실제 환자 데이터,
안저영상 training, 병원 내부 registry, 장기 artifact storage, 접근 정책,
감사 로그는 기관 환경에 맞게 PC2 capability와 운영 설정으로 연결해야 합니다.
