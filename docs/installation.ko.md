# 설치 방법

이 문서는 Secure PI Co-Scientist를 실행하기 위한 최소 설치 절차입니다.

## 1. 기본 요구사항

| 항목 | 요구사항 |
| --- | --- |
| Python | 3.10 이상 |
| Python package | backend/runtime 코드는 stdlib 중심 |
| Node.js/npm | React/Vite UI source를 수정하거나 다시 build할 때 필요 |
| OS | macOS, Linux, Windows 지원 목표 |
| local LLM | `llama.cpp` server |
| 데이터 | `examples/`의 synthetic 예시 파일 |

Windows에서는 PowerShell 또는 WSL을 사용할 수 있습니다. 문서의 `export`
명령은 macOS/Linux 기준이며, Windows PowerShell에서는 아래처럼 씁니다.

```powershell
$env:LLAMA_CPP_BASE_URL = "http://127.0.0.1:8080"
$env:LLAMA_CPP_MODEL = "qwen3.5-4b"
```

## 2. 저장소 받기

```bash
git clone https://github.com/RURUGURU/secure-pi-coscientist.git
cd secure-pi-coscientist
```

private repository이므로 GitHub 계정 권한이 필요합니다.

## 3. Python 설치와 동작 확인

개발 checkout에서는 editable install을 권장합니다. Python backend는 stdlib
중심이고, 이 설정을 해두면 `PYTHONPATH` 없이도 `pi_agent` package를 import할 수
있습니다.

```bash
python3 --version
python3 -m pip install -e .
python3 -m unittest discover -s tests -v
python3 scripts/check_plan_consistency.py
```

설치 없이 확인해야 하는 환경에서는 아래처럼 `PYTHONPATH=src`를 붙여 실행합니다.

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
PYTHONPATH=src python3 scripts/check_plan_consistency.py
```

현재 소스 검증 기준은 위 명령이 `OK`로 종료되는 것입니다. 테스트 개수와 실행
시간은 기능 추가와 장비 부하에 따라 달라질 수 있습니다.

fresh checkout 기준으로 같은 최소 실행성을 확인하려면 아래 smoke를 사용합니다.
이 명령은 현재 checkout을 임시 디렉터리에 복사한 뒤 `compileall`,
`check_plan_consistency`, `run_local_user_flow.py --self-check`를 새 checkout 안에서
실행합니다.

```bash
PYTHONPATH=src python3 scripts/run_fresh_checkout_smoke.py
```

정상 출력의 핵심은 아래입니다.

```text
fresh_checkout_smoke=started
step=copy_source ok
step=compileall ok
plan_consistency=ok
step=plan_consistency ok
local_user_flow_check=ok
step=local_user_flow ok
fresh_checkout_smoke=ok
```

## 4. React/Vite UI build

일반 사용자는 이미 build된 UI를 `run_local_user_flow.py` 또는
`run_remote_ui_demo.py`로 바로 볼 수 있습니다. UI
source를 수정한 경우에만 아래 명령으로 `src/pi_agent/web/static/` build output을
갱신합니다.

```bash
cd frontend
npm install
npm run build
cd ..
```

## 5. llama.cpp 설치

macOS 예시:

```bash
brew install llama.cpp
```

Linux/Windows에서는 `llama.cpp` 공식 빌드 또는 사전 빌드 binary를 준비한 뒤
`llama-server` 명령이 PATH에서 실행되는지 확인합니다.

```bash
llama-server --help
```

## 6. local LLM 서버 실행

PC2 또는 local test machine에서 실행합니다.

```bash
llama-server -hf unsloth/Qwen3.5-4B-GGUF:UD-Q4_K_XL --host 127.0.0.1 --port 8080
```

다른 터미널에서:

```bash
export LLAMA_CPP_BASE_URL=http://127.0.0.1:8080
export LLAMA_CPP_MODEL=qwen3.5-4b
PYTHONPATH=src python3 scripts/check_llama_cpp.py
```

기본 정책:

- `LLAMA_CPP_BASE_URL`은 loopback 주소만 허용합니다.
- 외부 LLM endpoint는 기본 차단됩니다.
- LLM이 없으면 가짜 응답으로 조용히 넘어가지 않고 명확히 실패합니다.

## 6. local LLM 실행 확인

`llama.cpp` 서버가 준비된 환경에서 실제 local LLM 경로를 확인합니다.

```bash
export LLAMA_CPP_BASE_URL=http://127.0.0.1:8080
export LLAMA_CPP_MODEL=qwen3.5-4b

PYTHONPATH=src python3 scripts/run_coscientist_demo.py --case safe_demo --backend llama_cpp
```

예상 상태:

```text
completed
```

## 7. loopback 계약 검증

PC1/PC2를 네트워크로 분리하기 전, 같은 public contract를 loopback에서 빠르게
확인할 수 있습니다. 이 명령은 worker/client/report 계약과 public output
검증을 확인합니다.

```bash
PYTHONPATH=src python3 scripts/run_loopback_contract_check.py \
  --session-id local-check-install
```

## 다음 단계

- [usage.ko.md](usage.ko.md): CLI, Web UI, goal mode 사용
- [examples.ko.md](examples.ko.md): 실행 예시
- [two_machine_setup.ko.md](two_machine_setup.ko.md): PC1/PC2 연결
