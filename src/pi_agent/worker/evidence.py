from __future__ import annotations

from dataclasses import dataclass
from typing import Any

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
    refs: tuple[EvidenceRef, ...]

    def to_prompt_payload(self) -> dict[str, Any]:
        return {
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

    bundle = EvidenceBundle(refs=tuple(refs))
    validate_public_payload(bundle.to_prompt_payload())
    return bundle
