from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol


class LLMBackendError(RuntimeError):
    """Raised when an explicitly selected LLM backend cannot complete a request."""


@dataclass(frozen=True)
class LLMRequest:
    """Prompt payload sent to a local LLM backend."""

    role: str
    prompt: str
    metadata: dict[str, str] = field(default_factory=dict)


class LLMBackend(Protocol):
    """Minimal text-generation backend used by demo agents."""

    name: str

    def generate(self, request: LLMRequest) -> str:
        """Return generated text or raise LLMBackendError."""
