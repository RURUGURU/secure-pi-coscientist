from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol

from pi_agent.harness.context import RunContext


@dataclass(frozen=True)
class AddonResult:
    """Traceable result returned by PI addons."""

    status: str
    payload: dict[str, Any]
    blocked_terms: list[str] = field(default_factory=list)


class PIAddon(Protocol):
    """Small callable capability controlled by the PI orchestrator."""

    name: str

    def run(self, context: RunContext, payload: dict[str, Any]) -> AddonResult:
        """Execute one addon step and return a traceable result."""
