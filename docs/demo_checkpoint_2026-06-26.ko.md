# Demo Checkpoint 2026-06-26

이 문서는 private GitHub checkpoint에서 실제로 확인한 실행 상태를 기록합니다.
목적은 성능 수치를 주장하는 것이 아니라, Secure PI Co-Scientist harness가
반복 가능한 데모 형태로 준비됐는지 확인하는 것입니다.

## 고정된 실행 형태

```text
PC1 MacBook Web UI
-> direct numeric-IP secure worker
-> PC2 user systemd worker
-> PC2-local llama.cpp GPU server
-> data analysis / local LLM proposal
-> Sentinel + public release validator
-> public report
```

## 확인한 항목

| 항목 | 결과 |
| --- | --- |
| PC2 `llama.cpp` GPU server | `healthy` |
| PC2 worker process | `systemctl --user` service `active` |
| PC2 user linger | `Linger=yes` |
| PC2 `llama.cpp` container restart policy | `unless-stopped` |
| PC2 reboot recovery prerequisites | `pc2_reboot_recovery=ok` |
| PC2 reboot safety with active login gate | `reboot_safety=not_ready` because extra login sessions were present |
| PC2 non-destructive restart drill | worker restart `active`, llama.cpp restart `healthy` |
| PC1 post-restart smoke | `post_reboot_worker_smoke=ok` |
| PC2 worker Python | `/usr/bin/python3` |
| PC2 readiness | `pc2_readiness=ok` |
| PC1 remote UI preflight | `remote_ui_demo_check=ok` |
| PC1 -> PC2 direct check | `direct_ip=ok` |
| deployment gate | `go_no_go_status=ready` |
| local regression suite | `OK` |
| frontend build | `OK` |

## 중요한 보안 확인

- Worker token은 `.runtime/worker.env`에만 있고 stdout에 출력하지 않는다.
- PC1 Web UI는 worker endpoint를 raw URL로 렌더링하지 않고 endpoint kind만 보여준다.
- PC1은 `manifest_id`, `metrics_id`, `artifact_id`, released evidence ref만 보낸다.
- PC2는 private path, row-level record, token, raw LLM text를 public payload로 반환하지 않는다.
- `run_remote_ui_demo.py --check-only`는 worker health, command count, registry count, LLM status만 출력한다.
- `check_pc2_reboot_recovery.py`는 token, private path, 로그인 사용자명을 출력하지 않고
  worker/llama.cpp/user linger/active login count만 public evidence로 남긴다.

## 재현 명령

PC2에서 worker service 준비:

```bash
PYTHONPATH=src python3 scripts/prepare_pc2_runtime.py \
  --repo-dir "$PWD" \
  --bind-host "<pc2-private-ip>" \
  --allowed-client "<pc1-private-ip>" \
  --python-path "$(command -v python3)" \
  --generate-token \
  --with-example-registry \
  --overwrite-env \
  --overwrite-service \
  --start-user-service
```

PC1에서 remote UI 연결 확인:

```bash
PYTHONPATH=src python3 scripts/run_remote_ui_demo.py \
  --connection-env-file ./pc1-connection.env \
  --check-only
```

PC1에서 Web UI 실행:

```bash
export PI_AGENT_WEB_TOKEN='<web-session-token>'
export PI_WORKER_TIMEOUT_SECONDS=60

PYTHONPATH=src python3 scripts/run_remote_ui_demo.py \
  --connection-env-file ./pc1-connection.env \
  --host 127.0.0.1 \
  --port 8765
```

PC2에서 재부팅 전 자동복구 조건 확인:

```bash
PYTHONPATH=src python3 scripts/check_pc2_reboot_recovery.py \
  --session-id demo-reboot-check \
  --evidence-out runs/direct_ip_check/pc2_reboot_readiness.json
```

실제 재부팅 직전 active login safety gate:

```bash
PYTHONPATH=src python3 scripts/check_pc2_reboot_recovery.py \
  --session-id demo-reboot-check \
  --fail-on-active-logins
```

이번 checkpoint에서는 자동복구 전제조건은 `ok`였지만, 다른 로그인 세션이 있어
`reboot_safety=not_ready`였습니다. 따라서 실제 reboot는 실행하지 않았습니다.
이 판단은 작업 중인 사용자를 끊지 않기 위한 운영 안전 기준입니다.

대신 사용자 세션을 끊지 않는 범위에서 demo 전용 worker service와 `llama.cpp`
container만 재시작하는 restart drill은 통과했습니다.

```text
before_worker=active
before_llama=restart=unless-stopped state=running health=healthy
after_worker=active
after_llama=restart=unless-stopped state=running health=healthy
pc2_readiness=ok
```

재부팅 또는 maintenance window가 끝난 뒤 PC1 post-reboot smoke:

```bash
PYTHONPATH=src python3 scripts/run_post_reboot_worker_smoke.py \
  --connection-env-file ./pc1-connection.env \
  --session-id post-reboot-smoke
```

## 아직 production-ready가 아닌 것

- 실제 환자 데이터 연결
- 병원망 보안 심의, TLS/mTLS, 장기 audit log
- 실제 서버 재부팅 후 자동 복구 실측. 현재는 active login 세션 때문에 실제 reboot
  대신 비파괴 restart drill까지만 검증함.
- 장시간 부하 테스트
- 실제 안저영상 training 또는 SOTA 검증
