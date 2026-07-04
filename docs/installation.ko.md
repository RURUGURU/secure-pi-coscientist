# 설치 방법

가장 빠른 길은 **설치 없이 한 명령으로 실행**하는 것입니다. 개발용 설치와
local LLM 연결은 선택입니다.

## 0. 빠른 시작 (설치 불필요)

요구사항은 Python 3.10+ 하나입니다.

```bash
git clone https://github.com/RURUGURU/secure-pi-coscientist.git
cd secure-pi-coscientist
PYTHONPATH=src python3 scripts/run_local_user_flow.py
```

터미널에 `web_url=http://127.0.0.1:8765`가 보이면 브라우저로 엽니다. 이 한
명령이 PC1 Web UI와 loopback secure worker를 함께 띄워, 포함된 공개 예시로
**goal → 승인 → 데이터 분석 → public report** 흐름 전체를 보여줍니다. local
LLM이 없으면 LLM 단계는 `waiting_for_llm`으로 표시되고 나머지는 정상 동작합니다.

## 요구사항

| 항목 | 필요 시점 |
| --- | --- |
| Python 3.10+ | 항상 |
| Node.js / npm | UI source를 다시 build할 때만 |
| `llama.cpp` | 실제 local LLM 단계까지 볼 때만 |

## (선택) 개발용 설치와 검증

`PYTHONPATH=src` 없이 `pi_agent`를 import하려면 editable install을 합니다.

```bash
python3 -m pip install -e .
python3 -m unittest discover -s tests
python3 scripts/check_plan_consistency.py
```

설치 없이 소스만 검증하려면 같은 명령에 `PYTHONPATH=src`를 붙입니다.

```bash
PYTHONPATH=src python3 -m unittest discover -s tests
PYTHONPATH=src python3 scripts/check_plan_consistency.py
```

두 명령이 `OK`로 끝나면 소스 검증은 통과입니다.

## (선택) local LLM 연결

LLM 가설 제안까지 포함한 전체 loop를 보려면 PC2 역할에서 `llama.cpp`를
loopback으로 띄웁니다. macOS는 `brew install llama.cpp`, Linux는 공식 빌드의
`llama-server`를 PATH에 둡니다.

```bash
llama-server -hf unsloth/Qwen3.5-4B-GGUF:UD-Q4_K_XL --host 127.0.0.1 --port 8080
```

다른 터미널에서 연결을 확인합니다.

```bash
export LLAMA_CPP_BASE_URL=http://127.0.0.1:8080
export LLAMA_CPP_MODEL=qwen3.5-4b
PYTHONPATH=src python3 scripts/check_llama_cpp.py
```

`LLAMA_CPP_BASE_URL`은 loopback 주소만 허용하고, 외부 endpoint는 차단하며, LLM이
없으면 가짜 응답 없이 명확히 실패합니다.

## (선택) UI 다시 build

이미 build된 UI가 포함되어 있으므로 보통은 필요 없습니다. `frontend/` source를
수정한 경우에만 `src/pi_agent/web/static/`을 갱신합니다.

```bash
cd frontend && npm install && npm run build && cd ..
```

## (선택) Linux/macOS 단일 실행 파일 빌드

PyInstaller 빌드는 실행할 OS에서 직접 만듭니다. 이 저장소의 spec은 `examples/`
공개 예시 데이터와 `src/pi_agent/web/static/`의 build된 UI를 함께 묶습니다.

```bash
python3 -m pip install -e ".[packaging]"
pyinstaller --clean --noconfirm packaging/pyinstaller/secure_pi_coscientist.spec
./dist/secure-pi-coscientist --self-check --web-port 0
```

`local_user_flow_check=ok`가 나오면 실행 파일 안에서 Web UI, loopback secure
worker, 공개 예시 manifest, final report 흐름을 모두 읽은 것입니다. local
`llama.cpp`는 여전히 선택이며, 준비되지 않으면 LLM 단계만 `waiting_for_llm`으로
남습니다.

## 다음 단계

- [usage.ko.md](usage.ko.md): CLI, Web UI, goal mode 사용
- [examples.ko.md](examples.ko.md): 실행 예시
- [two_machine_setup.ko.md](two_machine_setup.ko.md): 역할을 두 장비로 분리
