# Co-Scientist 비교와 비평 기준

이 문서는 Secure PI Co-Scientist가 논문형 co-scientist와 어디까지 같고,
어디서부터 의도적으로 다른지 정리합니다.

## 외부 best practice 기준

Google AI Co-Scientist 계열은 연구 목표를 받아 여러 specialized agent가
가설을 생성, 평가, 개선하는 구조입니다. 공개 설명 기준으로는 Generation,
Reflection, Ranking, Evolution, Proximity, Meta-review 같은 agent가 있고,
Supervisor가 research plan과 worker queue를 조정합니다.

Virtual Lab 계열은 PI agent가 specialist agents와 critic agent를 이끌고,
structured meeting과 human feedback을 통해 연구 방향을 갱신합니다.

agent 제품 관점에서는 orchestration, tools, guardrails, human approval,
trace/eval이 분리되어야 디버깅과 안전성 검토가 가능합니다.

참고:

- Google Research AI Co-Scientist:
  https://research.google/blog/accelerating-scientific-breakthroughs-with-an-ai-co-scientist/
- Google DeepMind Co-Scientist:
  https://deepmind.google/blog/co-scientist-a-multi-agent-ai-partner-to-accelerate-research/
- Virtual Lab overview:
  https://aiagentindex.mit.edu/2024/virtual-lab/
- OpenAI Agents SDK guide:
  https://developers.openai.com/api/docs/guides/agents
- OpenAI Agents tracing:
  https://openai.github.io/openai-agents-python/tracing/
- Reference GitHub style reviewed by the user:
  https://github.com/The-Swarm-Corporation/AI-CoScientist

## 이 저장소의 정확한 위치

이 저장소는 full co-scientist reproduction이 아닙니다. 목표는 병원/연구실
내부망 demo에서 중요한 **PC1/PC2 privacy boundary**와 **public-safe release
contract**를 작게 검증하는 것입니다.

| 외부 패턴 | 이 저장소의 minimal analog | 상태 |
| --- | --- | --- |
| Supervisor / PI | PC1 goal store와 orchestrator | 구현 |
| Generation | `propose_hypothesis` / local demo ideator | 구현 |
| Reflection / Critic | `review_plan` / local demo critic | 구현 |
| Evolution | `evolve_plan` / revised hypothesis | 구현 |
| Meta-review | `finalize_report` | 제한적 구현 |
| Tools | PC2 worker command registry | 구현 |
| Guardrails | Sentinel + public release validator | 구현 |
| Tracing | trace JSONL + public goal event stream | 구현 |
| Human-in-the-loop | PC1 goal mode proposal approval | 구현 |
| Ranking tournament | 여러 후보 Elo/tournament 비교 | 미구현 |
| Proximity search | literature/embedding 기반 유사도 탐색 | 미구현 |
| Multi-agent debate | 다중 후보 pairwise debate | 미구현 |
| Real experiment execution | 실제 안저영상 training/evaluation | 미구현 |

## 비평가 관점의 제한 사항

- local CLI harness는 발표용 단일 흐름이며 human approval을 강제하지 않습니다.
- human approval은 PC1 goal mode에서 강제됩니다. raw worker API는 token과
  allowlist로 보호되지만, 모든 command에 approval token을 요구하는 전역
  worker policy는 아닙니다.
- LLM grounding은 public evidence card의 ID/type/summary 중심입니다.
  row-level evidence, private path, patient identifier는 prompt로 보내지
  않는 것이 목표입니다.
- final report는 deterministic assembly에 가깝고, 논문형 meta-review처럼
  대규모 후보 ranking 결과를 통합하지 않습니다.
- real `llama.cpp` happy path는 로컬 모델 서버가 준비된 환경에서 별도 smoke로
  확인해야 합니다. 전체 unit test는 fixture와 failure-path 검증을 포함합니다.
- split-PC direct-IP readiness/go/no-go evidence는 운영 환경마다 새로 생성해야 하며,
  `runs/`의 raw evidence는 git에 commit하지 않습니다.

## 왜 이 범위가 맞는가

Mac mini나 일반 연구실 PC에서 논문형 tournament/debate를 그대로 돌리면
모델 호출 수와 운영 복잡도가 커집니다. 현재 목표는 성능 개선이 아니라,
환자 데이터가 있는 PC2와 연구자가 쓰는 PC1 사이에서 어떤 정보가 넘어갈 수
있는지 검증하는 것입니다.

따라서 v1의 성공 기준은 다음입니다.

- PC2 private data가 PC1으로 직접 노출되지 않는다.
- local LLM endpoint는 기본적으로 loopback에 묶인다.
- public card/event/report는 release validator를 통과해야 한다.
- data preflight 이후에만 LLM proposal을 진행한다.
- 실험/분석 step은 human approval 이후 실행된다.
- direct-IP demo는 readiness/direct smoke/go/no-go evidence로 증명한다.
