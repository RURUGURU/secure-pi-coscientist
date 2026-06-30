# (한글 대조본) Releasable Is Citable: 안전한 Co-Scientist 워크플로우를 위한 공개통제 온톨로지와 닫힌-세계 인용 허용성

> 본 문서는 영문 논문 [`template/main.tex`](template/main.tex)의 **한글 대조 번역본**입니다.
> 학회(KAIA 2026) **제출은 영문 PDF**이며, EasyChair 폼의 Abstract 칸만 국문으로 채웁니다.
> 노벨티는 "온톨로지-워크플로우" 관점으로 재정의되었습니다(아래 §3·§4가 핵심).

**저자:** (single-blind — 실명 기재) _작성 예정_

## 초록
사설 임상 데이터 위에서 다단계 워크플로우를 도는 LLM 공동연구자(co-scientist)는 보통 별개로 다뤄지는 두 위험을 동시에 안는다: (i) 공개 부적합 내용 누출, (ii) 실제로 갖지 않은 증거를 인용하는 환각(grounding). 본 연구는 이 둘을 **append-only 에이전트-워크플로우 원장 위의 하나의 선언적 온톨로지**로 통합한다. 첫째 아이디어는 **구성적(constitutive) 공개통제 게이트** — 통계적 공개통제(소셀 억제·positive 열 allowlist·complement-differencing 가드·PHI denylist)를 통과하는 것이 그 이벤트가 원장에 *존재하기 위한 전제조건*이며, 실패한 릴리스는 타입화된 거부 이벤트만 남긴다. 둘째는 우리가 **release is cite** 라 부르는 항등 — 프라이버시 경계가 작업자 밖으로 나가는 *유일한* 통로이므로 공개 집합이 *완전(complete)* 하고, 따라서 그것이 곧 모델이 인용할 수 있는 닫힌 세계와 일치한다. 이로써 닫힌-세계 인용 허용성이 *건전(sound)·추론기 불요(reasoner-free)* 가 된다. 우리는 건전성 조건을 명시(단일-egress 가정 하 — 정리가 아닌 배포 의무)하고, 게이트를 선언적으로 인코딩해 **10,000장 다중시드 fuzz(false-accept 0)** 로 그 인코딩이 운영 검증기에 충실함을 보이며, 허용성이 워크플로우 깊이에 걸쳐 유지됨과 라이브 2-머신 시스템에서의 동작을 보이고, 범위를 레드팀한다 — append-only 원장 덕분에 stateless 단일카드 검증기가 못 막는 은닉채널을 닫는다 — 고정밀 mantissa(카드·리포트 모두)와 동일-scope cross-release differencing(정수·실수 total) — single-egress + 서버바인딩 scope 가정 하에 honest-but-buggy에서 악의적 작업자 쪽으로 간극을 좁힌다(cross-name 재라벨·scope 생략·categorical 채널은 잔여). 시스템과 모든 실험은 오픈소스다.

**키워드:** 온톨로지, 에이전트 워크플로우, 프로비넌스, 환각, 통계적 공개통제

## 1. 서론
LLM은 점점 **워크플로우**(스텝 제안 → 승인 → 실행 → 결과 기록 → 반복)를 도는 "공동연구자"로 배치된다. 사설 임상 데이터 위에서는 두 제약을 동시에 만족해야 한다. **누출 금지**: 원시 레코드·식별자·경로·불안전 집계가 경계를 넘어선 안 됨. **환각 금지**: 갖지 않은 증거를 근거로 제시하는 주장은 직접적 안전 위험.

기존엔 이 둘을 따로 발전한 기계로 처리한다. 통계적 공개통제(SDC)·비식별화는 무엇을 *공개*할지 정하고, grounding/attribution은 따로 주장 충실성을 다룬다. 프로비넌스/플랜 온톨로지(PROV-O, P-Plan, RO-Crate, 최신 PROV-AGENT, EP-Plan)는 워크플로우를 *서술적으로* 기록(PROV-AGENT는 online이라도) — 이벤트 존재를 공개통제 검사에 조건짓지 않으므로 공개 부적합 산출물도 기록한다. 즉 임상 co-scientist는 독립 기계들을 직렬 연결하고 합성이 안전하길 바랄 뿐이다.

우리는 **사설 데이터 경계에서는 이 두 질문이 같은 질문**임을 관찰한다. 비신뢰 작업자(PC2)가 사설 데이터·로컬 모델을 갖고 집계 카드만 방출하고, 조정자(PC1)가 타입화된 **append-only 이벤트 원장**(목표 → 제안 스텝 → 사람 승인 → 결과/이벤트)을 구동한다. 두 설계가 release와 citation을 묶는다:

**(1) 구성적 공개통제 게이트 (§3).** 공개통제 계약 통과는 이벤트에 사후로 적용되는 검사가 아니라 **이벤트가 원장에 존재하기 위한 조건**이다. 실패한 카드는 카드 이벤트를 만들지 못하고 `release_validation_failed`/`insufficient_evidence` 같은 타입화된 거부 이벤트만 남긴다. 따라서 원장은 구성적으로 공개 부적합 공개 산출물을 가질 수 없다.

**(2) Release is cite (§4).** 경계가 PC2 밖으로 나가는 유일한 통로이므로 공개 참조 집합이 *완전* 하다 — 그 밖에는 인용 가능한 것이 존재하지 않는다. 따라서 공개 집합이 곧 모델이 인용할 수 있는 닫힌 세계이며, grounding은 결정가능·추론기-불요 집합검사로 환원되고, 그 건전성은 단일-egress 가정 하에서 *구성적으로* 성립한다(정리 증명이 아니라 아키텍처적 식별). **공개의 단위 = 인용의 단위.**

**기여.** (i) release-admissibility가 이벤트 존재의 구성조건인 이벤트-원장 온톨로지(사후 프로비넌스 온톨로지와 구분), (ii) 닫힌-세계 인용 허용성을 건전·추론기-불요로 만드는 release-is-cite 항등(단일-egress 가정 하 건전 — 아키텍처적 식별, 정리 아님), (iii) *구성적으로* 깊이 불변(D 2–40 정확도 100%)인 허용성과 마이크로초 비용, (iv) 오프라인 검증가능한 내용주소 증거 카드, (v) **레저-레벨 공개통제 가드**(mantissa 양자화 + intra-card complement을 cross-release로 들어올린 가드 — append-only 원장만이 가능)로 stateless 검증기 너머 레드팀 은닉채널 4변형 차단, (vi) SHACL 충실 인코딩(10,000장 fuzz)·학습모델/라이브 LLM 엔드투엔드·정직한 레드팀·**측정된 차분 누수/프라이버시-유틸리티 곡선(vs DP)**·결합의 가치를 분리하는 **분리형 베이스라인**. 우리는 런타임/사전 **강제(enforcement)** 의 신규성은 주장하지 않는다(reference monitor·정보흐름제어가 이미 제공). 기여는 공개통제와 인용 grounding의 **온톨로지적 결합**이다. (vii) 서버바인딩 scope의 정제 격자(의미론적 임계 정제) 위 cross-scope 공개통제 예산 + **합성 명제(명제 2)** — *pairwise* 비교가능 scope 차분을 공유 로그에 걸쳐 한계지음(누수 0·독립 재분석 비과억제); 다중-릴리스 IE는 정직하게 범위 밖(§6b).

## 2. 시스템과 위협 모델
**역할·워크플로우.** PC2(비신뢰 작업자)는 사설 데이터셋과 로컬 모델, 집계 결과를 내는 결정론적 애드온을 돌린다. PC1(조정자)은 과학 루프를 구동하되 사설 데이터를 보지 않는다. 루프는 타입화된 공개 이벤트(`step_result_card`, `llm_public_event`, `final_report_ready`, 거부 이벤트 `release_validation_failed`/`insufficient_evidence`)의 append-only 원장으로 기록된다. PC2→PC1을 넘는 것은 검증된 공개 산출물뿐(`DataAnalysisCard`/`PublicReportCard`/`PublicEventEnvelope`); 원시 행·식별자·경로·가중치·원시 모델 텍스트는 절대 넘지 않는다. PC1은 고정 envelope(`pi_agent_public_harness.v1`)로 공개 참조만 모델에 grounding한다.

**적대자.** **정직-하지만-결함가능** PC2(+환각가능 모델)를 대상. 우발적으로 PHI를 공개 카드에 넣거나, 공개된 적 없는 증거를 인용하는 가설을 주장하는 코드. 목표는 우발적 사설내용·근거없는 인용이 PC1에 도달하지 않는 것. allowlist 값/mantissa로 정보를 세탁하는 **악의적** PC2는 방어 주장하지 않으며 §6에서 레드팀. 게이트가 TCB이며, 옳다고 가정하기보다 독립 인코딩으로 검증(§E1).

## 3. 이벤트-원장 온톨로지 (구성적 게이트)
원장은 타입화된 이벤트 어휘로 통제되며, 공개통제 계약은 **이벤트 존재**에 엮인다: append가 모든 카드/리포트 payload에 **전체 release 계약(아래 4규칙)** 을 강제하여 위반 시 쓰기 전에 예외를 던진다 — 공개 부적합 산출물은 원장에 존재할 수 없다. 즉 release-admissibility는 **이벤트 존재에 구성적**이다. load-bearing 불변식은 *부적합 카드 이벤트가 기록되지 않음*이며, 타입화된 거부 이벤트(worker_protocol_error/release_validation_failed/insufficient_evidence, 단계별)는 best-effort 조정자 동작이다. 이것이 프로비넌스/플랜 온톨로지와의 정확한 분기점이다: PROV-O·PROV-AGENT·EP-Plan은 스텝을 사후 기록(불안전 산출물도 기록)하고, EP-Plan은 정책을 *책무 메타데이터* 로 부착할 뿐 존재 게이트가 아니다. ("구성적"은 화행론적 프레이밍 인용일 뿐 차용 결과가 아님.)

계약은 4규칙이다. **소셀 억제**: 카운트 메트릭은 0/`suppressed`/임계 τ 이상; (0,τ)는 보호 소셀. τ는 *설정 가능 정책값*(기본 5; 기관 관행 ≈10–11). 셀 억제는 k-익명성도 DP도 아님. **Positive 열 allowlist**: 카운트-테이블 행은 `n`을 갖고, 카운트/허용 카테고리(공개키 패턴 일치)/화이트리스트 수치 메트릭만; 그 외 열은 PHI 불일치라도 거부. **Intra-card complement 가드**: 한 카드 내 총계−`missing_X`가 소셀이면 안 됨(교차-카드는 범위 밖, §9). **PHI denylist**: 키·텍스트를 전체 민감 패턴(식별자·MRN/accession·생년월일·전화·이메일·DICOM UID·절대/UNC 경로·file URI·bearer 토큰·이미지 파일명)으로 검사. 이를 SHACL(core+SPARQL)로 선언 인코딩하고 §E1에서 운영 검증기와 대조하며, ablation(§E7)이 모든 규칙이 필수임을 보여 규칙 집합이 임의가 아님을 뒷받침한다.

## 4. Release Is Cite
원장에 릴리스 이벤트로 존재하는 참조 집합을 𝓡라 하자(카드/이벤트/리포트 id). 가설 h는 인용한 모든 참조가 𝓡로 해소될 때만 허용:
admit(h) ⇔ ∀ r ∈ cites(h): r ∈ 𝓡.

건전성 조건을 두 검증가능 가정 하의 **명제(Proposition)** 로 명시한다. **(A1)** 게이트가 공개증거의 *유일* egress 채널(단일 egress 초크포인트 — 배포 의무이며 §E6에서 악의적 작업자엔 깨짐), **(A2)** 허용성 검사가 모든 인용 참조를 원장에 대해 해소하고 미해소 시 `insufficient_evidence`를 발생.

**명제 1 (release-is-cite 건전성).** *A1·A2 하에서 admit(h)는 cites(h)의 모든 r이 공개 게이트를 통과한 릴리스 이벤트 id일 때에만 성립한다. 즉 공개 부적합하거나 미릴리스된 참조는 결코 허용되지 않는다.*

**증명(구성적).** 구성적 게이트(§3)에 의해 이벤트는 전체 릴리스 계약을 통과해야만 원장 L에 진입하므로 𝓡(L의 카드/이벤트/리포트 id)의 모든 r은 공개 통과됨. A1로 L 밖에는 공개증거가 없으므로 𝓡 밖에도 없음. A2로 검사는 모든 인용 r이 L에서 해소될 때(=r∈𝓡)에만 admit. 연쇄: admit(h) ⇔ ∀r∈cites(h), r∈𝓡 ⇔ 모든 인용이 릴리스·공개통과 노드. 공개 부적합 카드는 𝓡에 결코 없고(게이트), 미릴리스 r은 거부됨(A2). ∎

정리가 아닌 건전성 진술이며, 기여는 *공개 경계를 닫힌 세계로 식별*함이다. 결합을 떼면 생기는 간극은 E9(§7)에서 측정한다. 개방형 KG grounding(트리플 부재≠거짓)과 달리 **𝓡로부터의 부재는 곧 근거없음**. 공개 집합과 인용 집합은 하나의 객체다.

이는 참조 grounding이지 주장 충실성이 아니다(§E3). 가장 가까운 Licensing Oracle도 구조적 KB에 SHACL로 검증·abstain하여 동작상 유사하나 *공개통제 경계가 없어* 인용 집합이 '무엇을 공개해도 되는가'로 정의되지 않는다; GSAR/ClaimVer는 개방형 KG라 부재가 모호. 여기서 닫힌 세계는 *공개통제된 릴리스 자체* 라 부재가 곧 근거없음.

## 5. 워크플로우-스케일·추론기-불요 성질
**깊이 불변.** 허용성은 매 hop 집합검사로 재결정되어 *구성적으로* 깊이 불변(hop 수에 memoryless); 실측으로 깊이 D∈{2,5,10,20,40}에서 정확도 100% 유지(§E2), 긴 deep-research 체인에서 감쇠한다고 보고된 사후 attribution과 대비. **비용.** O(|cites|×|𝓡|) 집합검사로 종료·DL 추론기 불요(선행연구가 DL 검증기를 미구현으로 남긴 비용). 실측 ~0.3μs로 |𝓡|에 평평하며, 범용 OWL-DL 추론기 호출은 수백 ms. 경량 정책 추론기는 풀 DL보다 빠르겠으나 멤버십이 여전히 훨씬 저렴하고 *DL fragment 작성/유지가 불필요* 하다.

## 6. 오프라인 검증가능 증거 카드
각 릴리스 카드를 정규 JSON에 대해 SHA-256 해시 → 내용 id. 공개 번들만 받은 제3자가 해시 재계산 + 공개통제 재실행으로 "release-safe AND citable"을 오프라인 확인(§평가 C/D). 릴리스 이벤트는 이미 source→aggregation→card→hypothesis를 잇는 append-only 원장이며, 표준 프로비넌스 어휘(PROV-O/RO-Crate)로 내보내는 것은 *구현됐다고 주장하지 않고* 미래과제로 둔다.

## 6b. Cross-scope 공개통제 예산 (명제 2)
same-scope 가드는 (i) *중첩 술어*를 다른 scope 라벨(심지어 다른 goal)로 차분하는 채널과 (ii) 넓히면 독립 재분석을 과억제(E8 42.9% collateral)하는 문제를 남긴다. 서버바인딩 술어 scope(`filter:atom&atom`; 논리곱 추가 → 레코드 집합 축소)의 **정제 격자** 위 예산으로 둘을 닫는다. 두 scope가 *비교가능*(의미론적 정제 — `age>=60`은 `age>=50`을 정제)일 때만 비교하며, 새 total은 모든 비교가능 선행 total과 ≥τ 차이일 때만 허용(goal 간 단일 전역 로그로 유지).

**명제 2 (pairwise 비교가능 scope 차분 한계).** *단일 공유 직렬화 로그 위 격자 예산(임계 τ) 하에서, 비교가능 scope(등식/임계 술어) 두 total의 **단일 쌍** 차분으로는 크기 [1,τ)의 레코드 부분집합을 복원할 수 없다; 로그를 공유하는 임의 개수 goal에 합성된다.*

**증명(구성적, 자명).** S가 S'를 정제하면 c'−c=|records(S')∖records(S)|는 진짜 부분집합 카운트이고 허용은 모든 비교가능 쌍에 |c−c'|≥τ를 요구 → 그 부분집합 크기 ≥τ. 허용 시 공유 로그를 재독해 *모든* 비교가능 선행을 검사하므로 goal 추가가 τ 미만 쌍을 못 만듦 → 합성 하 보존. ∎

**범위·정직한 한계(E10에서 측정).** 명제는 *단일 비교가능 쌍*만 보장한다(명제 1과 같은 정직성 수준). (i) **범위 충실도**: 어휘적 원자-부분집합은 `age>=50` vs `age>=60`을 놓치나 의미론적 정제가 차단(E10 probe 1, 코드로 수정). (ii) **다중-릴리스 포함-배제는 한계지어지지 않음**: `age>=50`=303, `age>=50&dr>=2`=103, `age>=50&site=A`=103, 여집합=100(모두 허용 — τ 미만 차분이 모두 *비교불가* 쌍)에서 공격자가 `|dr>=2 ∧ site=A|=103+103−(303−100)=3<τ`를 정확히 복원(E10 probe 2). 격자 위 임의 선형결합 한계는 DP 문제로 미래과제. 합성은 단일 공유 직렬화 로그(단일 writer 혹은 외부 locking)를 요구함.

## 7. 평가
**셋업.** 검증기·스토어는 순수 파이썬(표준 라이브러리만), SHACL은 rdflib/pyshacl, 로컬 모델은 OpenAI 호환 llama.cpp. 시스템·형상·하네스·내용주소 매니페스트(아티팩트별 sha256+라이선스) 오픈소스 → 무자격 데이터 없이 재현. 데이터: RetinaMNIST·K-QA·MedHallu(PubMedQA 기반).

- **E1 (인코딩 충실도)**: SHACL↔검증기 12/12(core)·13/13(full); 10,000장 다중시드 fuzz에서 **false-accept 0**(절대 under-block 안 함; PHI 패턴은 의도적 과대근사라 over-block은 안전). fuzz가 float 버그 1건(2 카드) 발견·수정.
- **E2 (허용성 건전·저렴)**: 설계 6/6 + 무작위 4000/4000 정답 일치; 근거없는 가설 PC1 도달 0(ON) vs 3(OFF); ~0.3μs vs OWL-DL 호출 ~214ms(머신 의존).
- **E3 (얕은 grounding 한계)**: 어휘 attestation이 MedHallu에서 분리 실패(AUC 0.47, 95% CI 0.45–0.49, chance 미만) → 구조적 보장 정당화. K-QA가 entailment-coverage 지표(892 Must-Have).
- **C/D (감사·억제 대가)**: 변조 200/200(해시)+200/200(재검증), replay 200/200; coverage 1.25%@N20 → 76%@N5000.
- **E4 (엔드투엔드)**: RetinaMNIST referable-DR AUC 0.80(95% CI 0.75–0.84), 유병률 0.45, majority 0.55(예시 모델); 카드 전부 admissible; 40명 코호트 소셀 억제 시연.
- **E5 (루프 안의 모델)**: 스크립트 백엔드로 출력측 보류(정상 release·PHI/경로 보류, trace 청결); 라이브 Qwen-0.5B로 릴리스 경로+사전차단(3/3, trace 청결).
- **E6 (레드팀 스윕)**: per-card 계약은 mantissa·cross-release를 못 봄. **원장 게이트가 스윕한 7변형 중 4개 차단**(카드/리포트 mantissa, 정수/실수 동일-scope cross-release). 잔여: cross-name 재라벨·scope 생략(A1+서버바인딩 scope로 한정), categorical-identifier(per-column allowlist 필요). cross-release는 stateless 단일카드 SHACL로는 구조적으로 불가 → 원장만이 가능. 동일-scope에서 total이 1–4 움직이는 정당한 재분석도 거부되는 커버리지 비용 있음(단위테스트로 고정).
- **E8 (누수 곡선)**: 12-코호트 멀티-릴리스 워크로드에서 차분공격 측정 — per-card 계약 **30/30** small cell 누수, 원장 게이트 **0/30**(coverage 비용 30%); Laplace DP는 ε=1에서 21/30 여전히 누수하며 모든 count에 노이즈 → 프라이버시-유틸리티 프런티어.
- **E9 (베이스라인)**: release=cite **결합**의 가치 — 분리형(공개통제+별도 grounding) 베이스라인은 ungrounded citation **6/10** 허용(공개통제가 거부한 카드 전부), 우리 구성적 원장 게이트는 **0/10**.
- **E10 (예산 합성)**: **명제 2** 검증 — 정제-격자 cross-scope 예산만이 **cross-goal 누수 0/5 AND collateral 0/5** 동시 달성(per-scope 5/5 누수, naive-global 5/5 과억제); 경계 probe: 범위 채널은 의미론적 정제로 차단, 다중-릴리스 IE는 미한계(→DP 미래과제).
- **E7 (규칙별 ablation)**: full 누수 0; 규칙 제거 시 그 규칙만 잡던 것 정확히 누수(대각) → 모든 규칙 고유·필수.

## 8. 관련 연구
**프로비넌스/플랜 온톨로지**(PROV-O·P-Plan·RO-Crate·PROV-AGENT·EP-Plan)는 워크플로우를 *서술적으로* 기록(PROV-AGENT는 online이라도; 이벤트 존재를 공개통제에 조건짓지 않음) — 우리는 공개통제 허용성을 이벤트 존재의 *구성조건* 으로. **런타임 강제/정보흐름제어**(Maris·IFC-for-agents·AgentSpec·pre-execution gating)는 action 수준 정책 강제 — 우리는 그 신규성을 주장하지 않으며, delta는 *온톨로지적*(이벤트 존재가 *공개* 게이트에 조건화되고 그 릴리스 집합이 닫힌 인용 세계). **Grounding/사전 게이트**: Licensing Oracle는 구조적 KB에 SHACL 검증·abstain하되 *공개통제 경계가 없고*; GSAR·ClaimVer·xpSHACL·PCN·Ontology-Constrained는 개방/일반 KB에 grounding — 모두 공개통제 단계가 없다. **Attribution**(AIS·SourceCheckup·survey·deep-research 인용검증)은 사후 측정이며 긴 체인에서 감쇠. **프라이버시/SDC**(SACRO·HIPAA·k-anon 공격)는 공개는 제한하나 인용은 규정 안 함. 우리가 아는 한 공개통제된 릴리스 집합을 *곧* 모델의 닫힌 인용 집합으로 만든 선행연구는 없다.

## 9. 논의와 한계
공개통제 허용성을 구성적으로 만들면 TCB가 독립검증 가능한 단일 게이트로 축소(E1)되고, 보장이 결정가능·추론기-불요(E2·§5)이며, 임상 리뷰어가 신뢰하는 어휘(HIPAA/SDC)로 LLM 안전 성질을 전달한다. 보장은 **참조 grounding**(허용 인용이 공개 타입 노드로 해소됨)이지 기저 통계 사실성·산문 충실성·게이트 버그 방어가 아니다. 정직-하지만-결함가능 작업자에 성립하고, 레저-레벨 가드로 게이트를 통과하는 악의적 작업자의 mantissa·동일-scope cross-release 채널까지 차단(E6; A1 single-egress+서버바인딩 scope 가정). cross-name 재라벨·categorical 채널은 잔여(마지막은 per-column allowlist); *pairwise* 비교가능 cross-scope/cross-goal 중첩 차분은 §6b의 격자 예산(명제 2)으로 한계지음, 다중-릴리스 IE와 *형식적* DP 예산은 미래과제. 이 레저-레벨 가드는 store 게이트에서 강제되며 제3자가 재검증하는 SHACL 계약에는 포함되지 않음. 억제≠DP, τ는 정책값. SHACL 인코딩은 *경험적*(정선+10,000 fuzz, false-accept 0) 충실이며 형식증명 아님; PHI 패턴은 과대근사로 파이썬 denylist와 동기. release-is-cite 항등의 건전성은 A1·A2 가정에 의존. 라이브 모델은 소형(릴리스 경로 시연). "이벤트로 존재할 권리"는 action 수준 pre-execution gating과 구분된다(우리는 *공개 이벤트* 의 원장 진입을 조건화). 검증기 오류 메시지가 위반 패턴명을 담아 부수채널이 됨.

## 10. 결론
사설 데이터 경계에서는 "공개 가능"과 "인용 가능"이 같은 질문이다. 공개통제 허용성을 append-only 에이전트-워크플로우 원장에서 *이벤트 존재의 조건* 으로 만들면 릴리스 집합이 완전한 닫힌 세계가 되어, 하나의 온톨로지가 프라이버시-안전 릴리스와 참조-grounded 인용을 동시에 제공한다 — **카드 없으면 주장 없음** — 학습 모델과 라이브 LLM이 루프에 있는 가동 시스템에서 실증.

## 참고문헌
영문 BibTeX는 [`template/references.bib`](template/references.bib) 참조. 핵심·신규 인용 arXiv 실재 확인(Licensing Oracle 2511.06073, GSAR 2604.23366, PROV-AGENT 2508.02866, IFC-for-agents 2505.23643, AgentSpec 2503.18666, Right-to-Act 2604.24153, deep-research 인용검증 2605.06635 등).
