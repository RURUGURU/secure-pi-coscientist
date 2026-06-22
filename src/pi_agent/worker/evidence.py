from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from pi_agent.contracts.harness import (
    PUBLIC_HARNESS_EXCHANGE_TYPE,
    PUBLIC_HARNESS_PROTOCOL,
    PUBLIC_HARNESS_RECEIVER_ROLE,
    PUBLIC_HARNESS_SENDER_ROLE,
)
from pi_agent.contracts.release import validate_public_payload


class EvidenceError(ValueError):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class EvidenceRef:
    id: str
    type: str
    summary: str


@dataclass(frozen=True)
class EvidenceBundle:
    protocol: str
    sender_role: str
    receiver_role: str
    exchange_type: str
    refs: tuple[EvidenceRef, ...]

    def to_prompt_payload(self) -> dict[str, Any]:
        return {
            "protocol": self.protocol,
            "sender_role": self.sender_role,
            "receiver_role": self.receiver_role,
            "exchange_type": self.exchange_type,
            "refs": [
                {"id": ref.id, "type": ref.type, "summary": ref.summary}
                for ref in self.refs
            ]
        }


def require_evidence_bundle(payload: dict[str, Any]) -> EvidenceBundle:
    """Require public evidence before an LLM-backed worker command runs."""

    validate_public_payload(payload)
    raw_bundle = payload.get("evidence_bundle")
    if not isinstance(raw_bundle, dict):
        raise EvidenceError("insufficient_evidence")
    protocol = str(raw_bundle.get("protocol") or PUBLIC_HARNESS_PROTOCOL).strip()
    sender_role = str(raw_bundle.get("sender_role") or PUBLIC_HARNESS_SENDER_ROLE).strip()
    receiver_role = str(raw_bundle.get("receiver_role") or PUBLIC_HARNESS_RECEIVER_ROLE).strip()
    exchange_type = str(raw_bundle.get("exchange_type") or PUBLIC_HARNESS_EXCHANGE_TYPE).strip()
    if (
        protocol != PUBLIC_HARNESS_PROTOCOL
        or sender_role != PUBLIC_HARNESS_SENDER_ROLE
        or receiver_role != PUBLIC_HARNESS_RECEIVER_ROLE
        or exchange_type != PUBLIC_HARNESS_EXCHANGE_TYPE
    ):
        raise EvidenceError("invalid_evidence_protocol")

    raw_refs = raw_bundle.get("refs")
    if not isinstance(raw_refs, list) or not raw_refs:
        raise EvidenceError("insufficient_evidence")

    refs: list[EvidenceRef] = []
    for raw_ref in raw_refs:
        if not isinstance(raw_ref, dict):
            raise EvidenceError("insufficient_evidence")
        ref_id = str(raw_ref.get("id", "")).strip()
        ref_type = str(raw_ref.get("type", "")).strip()
        summary = str(raw_ref.get("summary", "")).strip()
        if not ref_id or not ref_type or not summary:
            raise EvidenceError("insufficient_evidence")
        refs.append(EvidenceRef(id=ref_id, type=ref_type, summary=summary))

    bundle = EvidenceBundle(
        protocol=protocol,
        sender_role=sender_role,
        receiver_role=receiver_role,
        exchange_type=exchange_type,
        refs=tuple(refs),
    )
    validate_public_payload(bundle.to_prompt_payload())
    return bundle
