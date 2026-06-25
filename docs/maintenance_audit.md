# 유지보수 감사 기록

private GitHub publish 전에 레거시 파일을 정리하고, 현재 코드와 문서가
Secure PI Co-Scientist의 공개 경계를 유지하는지 확인한 기록입니다.

## 감사 범위

- React/Vite operator console과 생성된 정적 asset
- Web goal API와 recent-goal resume API
- PC2 worker 배포 template
- README, screenshot, 한국어/영어 문서
- source, docs, tests, examples의 secret/private path 노출 여부

## 정리한 레거시 항목

- `src/`, `tests/`, `scripts/` 아래의 Python `__pycache__`와 `.pyc` 파일 제거
- 이전 Vite hash asset 제거 후 현재 production build asset만 유지
- 오래된 GPU/operator screenshot 세트 제거
- README의 중복 screenshot table 제거
- 현재 desktop/mobile operator console screenshot과 design concept만
  `docs/assets/`에 유지

## 감사 결과

| Severity | Area | Finding | Status |
| --- | --- | --- | --- |
| Major | Frontend maintainability | `frontend/src/App.jsx`의 event model과 주요 UI panel을 `frontend/src/lib/`와 `frontend/src/components/`로 분리했습니다. | Pass, 이후에는 작은 component 단위로 유지보수. |
| Major | Compatibility surface | `/api/run`, `/api/trace`는 CLI/legacy trace 확인을 위한 compatibility endpoint로 남아 있습니다. | 의도적으로 유지. `PI_AGENT_ENABLE_COMPAT_API` 없이는 비활성화. |
| Major | Public release boundary | UI는 goal/event/report의 public payload만 읽고 raw worker URL, private registry path, raw model text를 요청하지 않습니다. | Pass |
| Major | Secret exposure | worker token은 placeholder만 문서화되어 있고, publish 대상 문서/template/source에서 live token/IP/user credential은 발견되지 않았습니다. | Pass |
| Minor | Static assets | Vite hash asset은 rebuild 때마다 바뀌므로 commit 전 stale asset 삭제가 필요합니다. | Pass |

## 보안 확인

publish audit에서 아래 노출 유형을 검색했습니다.

- 임시 test server의 live direct IP
- 임시 PC2 setup에서 쓰인 username/host fragment
- 로컬 절대 경로와 사용자별 home directory
- 의도된 red-team/test fixture 밖의 `patient_id:`, `MRN:` 패턴
- tests/red-team docs 밖의 실제 `Authorization: Bearer ...` 값
- red-team case 밖의 non-loopback `LLAMA_CPP_BASE_URL`

민감 payload 차단을 검증하기 위한 tests/red-team registry에는 의도된 canary
문자열이 남아 있습니다. 이 항목들은 public release validator가 차단해야 하는
입력 예시이므로 publish leak로 보지 않았습니다.

## QA/QC 상태

| Check | Status |
| --- | --- |
| React production build | Pass |
| Web UI smoke flow | Pass |
| Desktop screenshot inspection | Pass |
| Mobile screenshot inspection | Pass |
| Python regression suite | Pass |
| Plan consistency check | Pass |
| Secret/private path publish scan | Pass, intentional test/red-team fixtures 제외 |

## 잔여 리스크

- React console은 `eventModel`, `ApprovalQueue`, `OperatorShell`,
  `ReportPanel`, `GuidedFlow`로 1차 분리되었습니다. 다음 refactor는 API action
  hook과 download/export 동작을 더 작은 단위로 나누는 것입니다.
- Compatibility API 삭제는 문서화된 CLI/debug 동작과 regression test를 바꾸므로,
  별도 breaking cleanup으로 진행해야 합니다.
