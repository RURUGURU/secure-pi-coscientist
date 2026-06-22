# 설치 방법

이 문서는 Secure PI Co-Scientist를 실행하기 위한 최소 설치 절차입니다.

## 1. 기본 요구사항

| 항목 | 요구사항 |
| --- | --- |
| Python | 3.10 이상 |
| Python package | 프로젝트 코드는 stdlib-only |
| OS | macOS, Linux, Windows 지원 목표 |
| local LLM | `llama.cpp` server |
| 데이터 | `examples/`의 synthetic demo 파일 |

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

## 3. Python 동작 확인

패키지 설치 없이 바로 테스트할 수 있습니다.

```bash
python3 --version
PYTHONPATH=src python3 -m unittest discover -s tests -v
PYTHONPATH=src python3 scripts/check_plan_consistency.py
```

현재 검증된 기준:

현재 소스 검증 기준은 `274` tests, `OK`입니다. 실행 시간은 장비와 부하에 따라
달라질 수 있습니다.

## 4. llama.cpp 설치

macOS 예시:

```bash
brew install llama.cpp
```

Linux/Windows에서는 `llama.cpp` 공식 빌드 또는 사전 빌드 binary를 준비한 뒤
`llama-server` 명령이 PATH에서 실행되는지 확인합니다.

```bash
llama-server --help
```

## 5. local LLM 서버 실행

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

## 6. local LLM smoke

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

## 7. 개발용 loopback smoke

PC1/PC2를 네트워크로 분리하기 전, 같은 public contract를 loopback에서 빠르게
확인할 수 있습니다. 이 명령은 배포 방식이 아니라 worker/client/report 계약을
점검하는 개발용 smoke입니다.

```bash
PYTHONPATH=src python3 scripts/run_local_rehearsal_smoke.py \
  --session-id local-smoke-install
```

## 다음 단계

- [usage.ko.md](usage.ko.md): CLI, Web UI, goal mode 사용
- [examples.ko.md](examples.ko.md): 실행 예시
- [two_machine_setup.ko.md](two_machine_setup.ko.md): PC1/PC2 연결
