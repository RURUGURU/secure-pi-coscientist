from __future__ import annotations

import os

from pi_agent.llm.base import LLMBackend
from pi_agent.llm.llama_cpp_backend import LlamaCppBackend


def resolve_backend(backend_name: str | None = None) -> LLMBackend:
    """Resolve the requested LLM backend without silent fallback."""

    name = (backend_name or os.environ.get("PI_AGENT_BACKEND") or "llama_cpp").strip()
    if name == "llama_cpp":
        return LlamaCppBackend.from_env()
    raise ValueError(f"Unknown backend: {name}")
