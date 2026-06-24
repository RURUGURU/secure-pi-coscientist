from __future__ import annotations

from pi_agent.addons.base import AddonResult
from pi_agent.harness.context import RunContext
from pi_agent.llm.base import LLMBackend, LLMBackendError, LLMRequest


class LLMAddon:
    """Text generation addon backed by the configured local LLM."""

    name = "llm"

    def __init__(self, backend: LLMBackend) -> None:
        self.backend = backend

    def run(self, context: RunContext, payload: dict[str, object]) -> AddonResult:
        role = str(payload["role"])
        prompt = str(payload["prompt"])
        metadata = {str(k): str(v) for k, v in dict(payload.get("metadata", {})).items()}
        try:
            content = self.backend.generate(LLMRequest(role=role, prompt=prompt, metadata=metadata))
        except LLMBackendError as exc:
            context.add_capability_status(self.name, "llama_cpp_unavailable", role)
            return AddonResult(
                status="llama_cpp_unavailable",
                payload={"backend": self.backend.name, "reason": str(exc), "role": role},
            )

        context.add_capability_status(self.name, "ok", role)
        return AddonResult(status="ok", payload={"content": content, "backend": self.backend.name, "role": role})
