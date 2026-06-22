from __future__ import annotations

import argparse
import os
import sys

from pi_agent.llm.base import LLMBackendError
from pi_agent.llm.llama_cpp_backend import LlamaCppBackend


def main() -> int:
    parser = argparse.ArgumentParser(description="Check llama.cpp OpenAI-compatible endpoint.")
    parser.add_argument("--base-url", default=os.environ.get("LLAMA_CPP_BASE_URL", "http://127.0.0.1:8080"))
    parser.add_argument("--model", default=os.environ.get("LLAMA_CPP_MODEL", "qwen3.5-4b"))
    args = parser.parse_args()

    backend = LlamaCppBackend(base_url=args.base_url.rstrip("/"), model=args.model)
    try:
        payload = backend.health_check()
    except LLMBackendError as exc:
        print(f"llama_cpp_unavailable: {exc}")
        return 3

    print("llama_cpp_available")
    print(f"base_url={backend.base_url}")
    print(f"model={backend.model}")
    print(f"response_keys={','.join(sorted(payload.keys()))}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
