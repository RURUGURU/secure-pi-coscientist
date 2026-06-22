from __future__ import annotations

from dataclasses import asdict, dataclass, replace
import hashlib
import json
import time
from typing import Any

from pi_agent.contracts.release import validate_public_payload


class ProposalApprovalError(ValueError):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def _stable_json(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


MULTI_STEP_ARG_KEYS = {"steps", "commands", "experiments", "plan_steps"}


def _reject_multi_step_command_args(command_args: dict[str, Any]) -> None:
    for key in MULTI_STEP_ARG_KEYS:
        value = command_args.get(key)
        # [AUDIT][Risk:Major][Scope:approval_boundary]
        # A single StepProposal is the unit a human approves and PC2 executes.
        # Batched LLM plans must be split by PI before approval, not smuggled
        # through one command_args payload.
        if isinstance(value, list) and len(value) > 1:
            raise ValueError("multi_step_proposal_not_allowed")


@dataclass(frozen=True)
class StepProposal:
    """Public-safe proposal that must be approved before execution."""

    goal_id: str
    step_id: str
    command: str
    command_args: dict[str, Any]
    evidence_refs: list[str]
    summary: str
    normalized_args_hash: str
    proposal_hash: str
    created_at_unix: float
    expires_at_unix: float
    approved_at_unix: float | None = None
    consumed_at_unix: float | None = None

    @classmethod
    def create(
        cls,
        *,
        goal_id: str,
        step_id: str,
        command: str,
        command_args: dict[str, Any],
        evidence_refs: list[str],
        summary: str,
        expires_in_seconds: int = 3600,
        created_at_unix: float | None = None,
    ) -> "StepProposal":
        if not evidence_refs:
            raise ValueError("insufficient_evidence")
        _reject_multi_step_command_args(command_args)
        created_at = time.time() if created_at_unix is None else created_at_unix
        normalized_args_hash = _sha256_hex(_stable_json(command_args))
        proposal_hash = _sha256_hex(
            _stable_json(
                {
                    "goal_id": goal_id,
                    "step_id": step_id,
                    "command": command,
                    "normalized_args_hash": normalized_args_hash,
                    "evidence_refs": sorted(evidence_refs),
                    "summary": summary,
                }
            )
        )
        proposal = cls(
            goal_id=goal_id,
            step_id=step_id,
            command=command,
            command_args=command_args,
            evidence_refs=list(evidence_refs),
            summary=summary,
            normalized_args_hash=normalized_args_hash,
            proposal_hash=proposal_hash,
            created_at_unix=created_at,
            expires_at_unix=created_at + expires_in_seconds,
        )
        proposal.to_public_dict()
        return proposal

    @classmethod
    def from_dict(cls, payload: dict[str, Any]) -> "StepProposal":
        return cls(
            goal_id=str(payload["goal_id"]),
            step_id=str(payload["step_id"]),
            command=str(payload["command"]),
            command_args=dict(payload["command_args"]),
            evidence_refs=list(payload["evidence_refs"]),
            summary=str(payload["summary"]),
            normalized_args_hash=str(payload["normalized_args_hash"]),
            proposal_hash=str(payload["proposal_hash"]),
            created_at_unix=float(payload["created_at_unix"]),
            expires_at_unix=float(payload["expires_at_unix"]),
            approved_at_unix=payload.get("approved_at_unix"),
            consumed_at_unix=payload.get("consumed_at_unix"),
        )

    def mark_approved(self, *, approved_at_unix: float | None = None) -> "StepProposal":
        return replace(self, approved_at_unix=time.time() if approved_at_unix is None else approved_at_unix)

    def mark_consumed(self, *, consumed_at_unix: float | None = None) -> "StepProposal":
        return replace(self, consumed_at_unix=time.time() if consumed_at_unix is None else consumed_at_unix)

    def to_public_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        validate_public_payload(payload)
        return payload
