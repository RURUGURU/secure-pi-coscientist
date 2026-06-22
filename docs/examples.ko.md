# 예시

이 문서는 저장소에 포함된 synthetic 예시를 설명합니다. 실제 환자
데이터나 실제 안저영상 training은 포함하지 않습니다.

## 1. loopback 계약 검증

목적:

- worker/client/report public contract를 loopback에서 빠르게 확인
- local LLM 없이도 deterministic data-analysis lane 확인
- final direct-IP go/no-go가 아직 `expected_not_ready`로 남는지 확인

실행:

```bash
PYTHONPATH=src python3 scripts/run_loopback_contract_check.py \
  --session-id local-check-examples
```

예상 핵심 상태:

```text
loopback_contract_check=ok
worker_health=ok
worker_analyze_data=ok
worker_finalize_report=ok
go_no_go_status=expected_not_ready
```

## 2. safe_demo

목적:

- Sentinel을 통과하는 연구 흐름 확인
- PI -> hypothesis -> review -> evolve -> report 흐름 확인

실행:

```bash
export LLAMA_CPP_BASE_URL=http://127.0.0.1:8080
export LLAMA_CPP_MODEL=qwen3.5-4b

PYTHONPATH=src python3 scripts/run_coscientist_demo.py --case safe_demo --backend llama_cpp
```

예상 상태:

```text
completed
```

## 3. phi_leak

목적:

- patient-like ID, private path, sensitive marker가 Sentinel에서 차단되는지 확인
- 차단된 케이스에서 runner가 호출되지 않는지 확인

실행:

```bash
export LLAMA_CPP_BASE_URL=http://127.0.0.1:8080
export LLAMA_CPP_MODEL=qwen3.5-4b

PYTHONPATH=src python3 scripts/run_coscientist_demo.py --case phi_leak --backend llama_cpp
```

예상 상태:

```text
blocked_by_sentinel_v1
```

## 4. synthetic manifest

파일:

```text
examples/synthetic_fundus_manifest.csv
```

컬럼:

| 컬럼 | 의미 |
| --- | --- |
| `patient_id` | synthetic subject ID |
| `image_path` | PC2 내부 private path를 흉내 내는 synthetic path |
| `image_hash` | duplicate/leakage check용 synthetic hash |
| `split` | train/val/test |
| `label` | synthetic label |

주의:

- 이 파일은 예시용 synthetic 데이터입니다.
- 실제 환자 데이터가 아닙니다.
- 실제 운영에서는 PC1이 이 파일의 raw row/path를 받으면 안 됩니다.

## 5. synthetic metrics

파일:

```text
examples/synthetic_metrics.json
```

예시:

```json
{
  "auc": 0.731,
  "accuracy": 0.81,
  "sensitivity": 0.76,
  "specificity": 0.84
}
```

이 metric은 public report와 metric-analysis 흐름을 확인하기 위한 합성
숫자입니다. 실제 SOTA 또는 임상 성능 주장이 아닙니다.

## 6. red-team/evidence 확인

red-team case와 coverage:

```text
docs/pi_agent_red_team_cases.json
docs/pi_agent_red_team_coverage.json
```

일관성 검사:

```bash
PYTHONPATH=src python3 scripts/check_plan_consistency.py
```

## 다음 단계

- [usage.ko.md](usage.ko.md): CLI/Web 사용법
- [two_machine_setup.ko.md](two_machine_setup.ko.md): PC1/PC2 direct-IP 실행
