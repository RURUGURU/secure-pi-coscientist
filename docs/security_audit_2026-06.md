# Secure PI Co-Scientist — 보안 감사 보고서 (2026-06)

> 범위: `src/pi_agent/**`, `frontend/**`, `scripts/**`, `deploy/pc2/**`, `tests/**`
> 방법: 서브시스템별 정적 분석 → 14개 공격면(attack surface) 적대적 수색(loop-until-dry) → 발견별 적대적 검증(refute) → 일부 항목 실측(empirical) 재현.
> 이 문서는 두 번의 패스를 통합한다. **Pass 1**(아키텍처/경계 분석)과 **Pass 2**(신규 취약점 심층 수색). 일부 항목은 `security-hardening-pass-2` 브랜치에서 **수정 완료**(아래 §6) 상태다.

---

## 1. 개요

**Secure PI Co-Scientist**는 병원/연구실 내부망용 local LLM 기반 secure co-scientist다. 핵심은 두 역할의 신뢰 경계(trust boundary)다.

- **PC1 / PI role** (`web/`, `goals/`, `remote/`, `frontend/`): 연구 질문, goal 세션, 사람 승인, 공개 리포트 검토. **private data를 보지 않는다.**
- **PC2 / secure worker** (`worker/`, `addons/`, `llm/`, `security/`, `contracts/`@egress): private data(CSV/JSON) + local llama.cpp + Sentinel + public release validator.

불변식(invariant):

1. PC2→PC1로는 **public-safe evidence(cards/events/reports)만** 교차. raw path/row/patient-id/token/raw-model-text 금지.
2. LLM은 PC2에서만, **loopback 전용**, released public evidence ref만 입력, raw 출력 미반환.
3. 모든 상태 변경은 **사람 승인** 필요. private 파일은 opaque ID로만 서버측 해소.
4. 운영 스크립트/출력은 token·private path·PHI를 **출력하지 않는다.**

**위협 모델 구분**: (A) 정직한 PC2 + 외부/네트워크 공격자, (B) 손상/악의적 PC2 또는 버그 있는 addon.

---

## 2. 종합 평가

핵심 신뢰 경계(PC2 egress 검증, LLM loopback 격리, 사람 승인 게이트)는 **구조적으로 견고**하다. 그러나 두 가지 비대칭이 경계의 강한 해석("신뢰 불가 PC2로부터도 PC1을 보호")을 약화시킨다.

1. **PC1 inbound 검증의 불완전성** — outbound는 전체 검증(`remote/client.py`)하지만, inbound(PC2 응답)는 일부 sub-field만 검증하고 raw dict를 그대로 브라우저로 전달(Pass 1 C1).
2. **release validator가 본질적으로 blacklist 정규식** — 타입 게이팅·인코딩·Unicode·키워드 앵커·컨테이너 fail-open 등 다수 우회(Pass 2 다수).

외부 공격자(threat A)에게 **실용적으로 악용 가능한 신규 항목은 F37(ReDoS) 하나**였으며, 본 브랜치에서 수정되었다. 나머지 대부분은 손상 PC2 전제(B)이거나 token/IP-allowlist/loopback 게이트 뒤에 있다.

---

## 3. Pass 1 — 아키텍처/경계 분석 결과

### CRITICAL
- **C1. PC1 inbound 전체 검증 부재 + raw `worker_result` 브라우저 전달** — `web/server.py:413-435`는 `public_card`/`public_report`/`public_event`만 검증하고 top-level dict의 임의 key는 무검증. `web/server.py:878,982`가 `worker_result`를 통째로 전송. 손상 PC2/버그 addon이 추가 필드로 private 데이터를 전달 가능. **권장**: `worker_result` 전체에 `validate_public_payload()` + command spec 기반 key allowlist 필터.

### HIGH
- **H1. 숫자형 PHI 미검사** — `contracts/release.py`: `_validate_text`가 `isinstance(value, str)`일 때만 실행. `{"patient_mrn": 123456}` 통과.
- **H2. count metric 이름 탐지 누락** — `contracts/cards.py`: `n_*/missing_*/*_count`만 인식. `total_rows`/`num_patients` 우회.
- **H3. release validator 정규식 우회 변형** — 대소문자, 구분자, unicode lookalike, path prefix 누락.
- **H4. timing-unsafe 토큰 비교** — `worker/auth.py:32`, `web/server.py:1092` 평문 `==` (not `hmac.compare_digest`).
- **H5. 미인증 `/api/health` 정보 노출**.
- **H6. 평문 HTTP 허용 + TLS 검증 부재** — `network.py`, `remote/client.py`.
- **H7. goals 저장소 동시성 race/TOCTOU** — `goals/store.py` 파일 락 부재.
- **H8. web 토큰 미설정 시 fail-open** — `web/server.py:1088-1089` `return True`.

### MEDIUM / LOW (요약)
응답/본문 크기 무제한(M1), validator 재귀 깊이 무제한(M2), report finalizer가 PC1 evidence_refs 신뢰(M3), addon 예외 silent 흡수(M4), 비집계 테이블 컬럼 누수(M5), 스크립트 안전성 스캔 약함(M6), malformed IP 수용(M7), small-cell 임계값 하드코딩(M8), event seq 단조성 미검증(M9). LOW: 로깅 무력화, key 앵커링 갭, frontend 런타임 스키마 미검증, placeholder 토큰, freshness 하드코딩 등.

---

## 4. Pass 2 — 신규 취약점 (직전 패스 제외)

규모: 153 후보 → 적대적 검증 → 126 확정/미확정, 27 refute.

### HIGH

| ID | 취약점 | 위치 | 모델 |
|----|--------|------|------|
| **H-1** ✅수정 | `raw_image_filename` 정규식 **ReDoS** (40KB→4.1s, body cap 없음) | `contracts/release.py:31`, `_read_json_body` | A(실용) |
| **H-2** ✅수정 | 잘못된 컨테이너 타입이 small-cell 억제를 **조용히 무력화** | `contracts/cards.py:36,60,99` | B |
| **H-3** | HF 이미지/모델 **가변 태그 런타임 다운로드**, 무결성 검증 0 | `deploy/pc2/docker-compose.gpu.yml`, `.env.example` | A(공급망) |
| **H-4** | 산술 **보수(complement) 차분**으로 small-cell 복원 | `addons/dataset_preflight.py:26-29` | both(A 성립) |

### MEDIUM (대부분 threat B / 게이트 뒤) — 발췌

- **M-1** ✅수정 카운트 검증이 `isinstance(int)` 게이팅 → `4.0`/`"4"`/`None`/list/dict 우회 (`cards.py:19-32`)
- **M-2** `n=0`이 `0 < value` 조건으로 통과 → *주의: 전면 차단은 정당한 "0건" 리포팅을 깨므로 미적용. 차분 위험은 H-4 보수 검사로 완화 권장.*
- **M-3** dict **키**에 PHI 텍스트 패턴 미적용 → `{'/home/patient/img.dcm': 5}` 통과 (`release.py:86-89`)
- **M-4** Unicode zero-width/RLO/lookalike 정규식 회피 (NFKC 미정규화)
- **M-5** PC2 오류 본문 `error`가 검증 없이 PC1로 전달·`goal.json` 영속화; path 패턴이 `/opt /var /tmp /etc` 누락
- **M-6** 손상 PC2가 `status`/위조 `public_card`/spurious `public_event`로 증거 위조·소집단 카운트 우회
- **M-7** PC2 `/api/health` 필드가 검증 없이 브라우저로
- **M-8** 합성 ID(`Subject-0042`)·**사람 이름**·DOB 미탐지 (HIPAA 식별자 맹점)
- **M-9** CSRF 방어 부재 — `_read_json_body` Content-Type 미검증
- **M-10** 매니페스트 CSV `utf-8`(not `utf-8-sig`) → BOM이 `patient_id` 헤더 오염 → SplitLeakage 중복 미탐지 `ok`
- **M-11** CSV formula injection(`=`/`+`/`@`) 라벨이 카드 행 키로 통과
- **M-12** `propose_step`이 승인된 미소비 스텝을 감사 이벤트 없이 무음 덮어쓰기
- **M-13** `consume_approved_step`에 만료 재검사 없음 → 만료 제안 무기한 실행
- **M-14** 워커 토큰이 `--token` argv 노출 (특히 장기 데몬 `run_secure_worker.py`)
- **M-15** 컨테이너 `network_mode: host`+RW 캐시+cap 미드롭, systemd `ProtectSystem=full`이 `/opt` 미보호
- **M-16** ✅수정 양 서버 DoS: 무제한 스레드·타임아웃 없음(slowloris), 음수 Content-Length→`read(-1)` 블록, body cap 없음
- **M-17** PC1 페이로드 전체가 `dict(payload)`로 LLM 프롬프트에 verbatim (키 allowlist 없음)
- **M-18** PC1 제어 `suppress_below`(상한 없음)·`analysis_scope`(임의 텍스트 covert channel)
- **M-19** `analyze_errors`가 `reads_private_data=True` 선언하나 카운트를 PC1 페이로드에서 수신
- **M-20** Markdown export `escapeMarkdown`이 `<>&` 미이스케이프 → `.md`에 HTML injection (※ `.html` export는 `escapeHtml`로 안전)

### LOW (방어심층·로컬·B-한정) — 발췌
리다이렉트 추종 토큰 유출, HTTP_PROXY 하이재킹, `localhost` 문자열만으로 루프백 판정, symlink TOCTOU, Sentinel↔release 패턴 drift, 인코딩 PHI, world-readable 시크릿/디렉터리, env newline injection, evidence self-attest 위조, full-precision float/subgroup/다세션 차분, 보안 헤더(CSP/XFO) 부재, `==` HMAC 비교, `::0` IPv6 broad-bind 우회 등.

---

## 5. 근본 원인 (반복 패턴)

1. **Blacklist 정규식의 본질적 불완전성** → 자유텍스트 public 필드를 **allowlist/구조화 출력**으로, 모델 hypothesis는 고정 템플릿으로. denylist는 "best-effort 보조"로 명문화.
2. **타입 게이팅 + fail-open** → 신뢰 경계 검증을 전부 **fail-closed(raise)**.
3. **PC2 응답 verbatim 신뢰·영속화** → 단일 chokepoint(`validate_public_payload` + 필드 enum allowlist), 오류/상태는 PC1-정의 enum으로만.
4. **입력 경계 부재** → 명령별 키 allowlist, body-size/필드 길이 hard cap, Content-Type 강제.
5. **가용성/원자성 위생 전무** → 스레드/타임아웃/cap, 비원자적 상태전이, except sibling 미포착.
6. **컨테이너·systemd 하드닝 부재** → 최소권한 컨테이너, digest/SHA 핀, `ProtectSystem=strict`.

---

## 6. 수정 현황 (`security-hardening-pass-2` 브랜치)

### 1차 배치
| 항목 | 변경 | 검증 |
|------|------|------|
| **H-1 / F37 ReDoS** | `release.py`/`sentinel.py`의 `raw_image_filename` quantifier를 `{1,255}`로 제한; `release.py`에 `MAX_PUBLIC_TEXT_LEN=20000` 텍스트 길이 cap | 40KB 입력 4.14s→**0.0000s** 실측 |
| **H-2 / F95** | `cards.py`의 metrics/tables/rows/sections/charts 컨테이너·요소 타입 불일치를 silent skip → **`PublicReleaseError` raise** | list/dict 오타입 전부 차단 실측 |
| **M-1** | `_validate_public_count_value`를 fail-closed로 — 카운트는 `int` 또는 `"suppressed"`만, 그 외(float/str/None/list/dict) raise | float/str/None/list 전부 차단 실측 |
| **M-16** | 양 서버 `_read_json_body`에 `validated_content_length`(음수/비숫자/초과 reject, 5MB cap) + 핸들러 소켓 `timeout`(web 60s, worker 120s) | 음수/비숫자/초과 reject 단위 테스트 |

### 2차 배치
| 항목 | 변경 | 검증 |
|------|------|------|
| **C1 / M-7** (PC1 inbound) | `remote/client.py`가 성공 응답 전체를 `validate_public_payload`로 검증(단일 ingress chokepoint) + 응답 크기 cap + no-redirect/no-proxy opener | `test_remote_client` 라이브 서버: unsafe 응답 차단·safe 통과 |
| **H4 (timing)** | `worker/auth.py`·`web/server.py` 토큰 비교를 `hmac.compare_digest`로 | 기존 auth 테스트 통과 |
| **M-5** | `_map_http_error`가 PC2 error 문자열을 snake_case enum으로 sanitize(원문 verbatim 영속화 차단) | sanitizer 단위 테스트 |
| **M-3 / M-4** | `release.py`: dict 키에도 텍스트 PHI 패턴 적용 + NFKC 정규화·zero-width/bidi 제거 | path-as-key·zero-width·fullwidth 우회 차단 실측 |
| **M-10** | `data_common.load_manifest`를 `utf-8-sig`로 + 중복 컬럼 reject | BOM 헤더·중복 컬럼 테스트 |
| **M-20** | `eventModel.escapeMarkdown`가 `<>&`도 중성화(.md export HTML injection 차단) | UI 스모크 통과 |
| **L-1/L-2** | client redirect 미추종(토큰 유출 방지)·env proxy 무시 | — |
| 회귀 테스트 | `tests/test_security_hardening.py`(+evasion/manifest/error-code) + `test_remote_client`(ingress) | **전체 376 테스트 통과** |

**미적용(의도적)**:
- **M-2**(n=0 전면 차단) — `data_common.py`가 0을 visible로 방출하므로 정당한 "0건=없음" 리포팅을 깸. 차분 위험은 H-4 보수 검사가 올바른 완화책.
- **M-13**(승인 후 실행 시 만료 재검사) — `web/server.py`의 "resume 후 재시도 가능" 설계와 충돌. 별도 실행 TTL 정책 필요.
- **H8** — `validate_web_bind_security`가 이미 non-loopback bind 시 토큰 강제(기동 거부). loopback fail-open은 로컬 개발 의도.

**Dead/legacy 점검**: `pyflakes` 결과 src 미사용 import 0·orphan 모듈 0·중복 빌드번들 0, `runs/`는 gitignore. 미사용 import 2건만 제거. compat API(`/api/run`,`/api/trace`)는 테스트·frontend-contract로 검증되는 default-off 기능이라 dead code 아님 → 보존.

**기존 테스트 영향 없음**: 전체 376 테스트 + plan_consistency + UI 스모크 통과.

---

## 7. 권장 다음 작업 (남은 항목)

1. **M-6 (심층 방어)** — 핸들러가 `worker_result`를 verbatim 전달하지 말고 command spec 기반 allowlist 필드로 재조립(현재 C1 client-side 검증으로 PHI 누출은 차단됨, 구조적 강화는 잔여).
2. **H-4** — release validator에 complement small-cell 가드(도메인 인지 정책 필요, 오탐 위험).
3. **H-3 / M-15** — 컨테이너 network/cap 하드닝, 이미지/모델 digest·SHA 핀.
4. **H7** — goals 저장소 `fcntl` 락(즉시) → SQLite(중기).
5. **M-8** — 합성 ID·사람 이름은 denylist로 한계 → 자유텍스트 public 필드를 구조화/allowlist로 전환.
6. **M-11 / M-18** — CSV formula injection 라벨 화이트리스트, `suppress_below` 상한·`analysis_scope` 서버 파생.
