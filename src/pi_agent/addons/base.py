from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol

from pi_agent.harness.context import RunContext


@dataclass(frozen=True)
class CapabilityResult:
    """Traceable result returned by PI Agent capabilities."""

    status: str
    payload: dict[str, Any]
    blocked_terms: list[str] = field(default_factory=list)


class PICapability(Protocol):
    """Small callable capability controlled by the PI orchestrator."""

    name: str

    def run(self, context: RunContext, payload: dict[str, Any]) -> CapabilityResult:
        """Execute one PI Agent capability step and return a traceable result."""


# Backward-compatible aliases for the historical module path and class names.
# New user-facing docs and API responses should use capability terminology.
AddonResult = CapabilityResult
PIAddon = PICapability
