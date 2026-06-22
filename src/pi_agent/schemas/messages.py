from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Literal


RunStatus = Literal[
    "completed",
    "blocked_by_sentinel_v1",
    "blocked_by_sentinel_v2",
    "llama_cpp_unavailable",
    "failed",
]


@dataclass(frozen=True)
class AgentMessage:
    """Structured message exchanged by the local co-scientist agents.

    Args:
        trace_id: Stable run id used to connect all trace events.
        sender: Agent or component that produced the message.
        recipient: Agent or component expected to consume the message.
        content: Text payload. The MVP must keep this free of patient data.
        metadata: Non-secret structured context.

    Raises:
        ValueError: If trace or routing fields are empty.
    """

    trace_id: str
    sender: str
    recipient: str
    content: str
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        # [QC][Invariant:traceability]
        # Agentic research runs must be auditable. Empty routing fields make it
        # impossible to reconstruct which agent produced or consumed a message.
        if not self.trace_id.strip():
            raise ValueError("trace_id must not be empty")
        if not self.sender.strip():
            raise ValueError("sender must not be empty")
        if not self.recipient.strip():
            raise ValueError("recipient must not be empty")


@dataclass(frozen=True)
class ResearchCard:
    """Structured card that wraps LLM text before another capability consumes it.

    The LLM is allowed to produce free text, but the harness owns this card
    shape so downstream capabilities can trace objective, hypothesis, safety, and
    next-action context without parsing arbitrary prose.
    """

    trace_id: str
    round_name: str
    objective: str
    hypothesis: str
    assumptions: list[str] = field(default_factory=list)
    evidence_refs: list[str] = field(default_factory=list)
    safety_flags: list[str] = field(default_factory=list)
    review_verdict: str = "pending"
    next_action: str = "sentinel_review"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class SentinelResult:
    """Sentinel decision for a candidate agent message."""

    is_allowed: bool
    blocked_terms: list[str]
    redacted_content: str
    reason: str


@dataclass(frozen=True)
class ToyExperimentSpec:
    """Deterministic toy experiment specification produced by Builder."""

    trace_id: str
    name: str
    hypothesis: str
    steps: list[str]


@dataclass(frozen=True)
class ToyExperimentResult:
    """Toy result used to prove the harness path, not model performance."""

    trace_id: str
    name: str
    status: Literal["completed"]
    artifact_path: str
    observations: list[str]


@dataclass(frozen=True)
class CoScientistRunResult:
    """Final result returned by the local co-scientist harness."""

    trace_id: str
    case: str
    status: RunStatus
    trace_path: str
    report: str
    backend: str = "llama_cpp"
    artifact_paths: dict[str, str] = field(default_factory=dict)
    artifact_paths_public: dict[str, str] = field(default_factory=dict)
    events: list[dict[str, Any]] = field(default_factory=list)
    blocked_terms: list[str] = field(default_factory=list)
    capabilities: list[dict[str, str]] = field(default_factory=list)
    addons: list[dict[str, str]] = field(default_factory=list)
