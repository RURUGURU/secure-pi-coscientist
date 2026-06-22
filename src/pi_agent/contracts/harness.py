from __future__ import annotations

from typing import Any


PUBLIC_HARNESS_PROTOCOL = "pi_agent_public_harness.v1"
PUBLIC_HARNESS_SENDER_ROLE = "pc1_pi_orchestrator"
PUBLIC_HARNESS_RECEIVER_ROLE = "pc2_secure_worker_llm"
PUBLIC_HARNESS_EXCHANGE_TYPE = "released_public_evidence_refs"


def make_public_harness_evidence_bundle(refs: list[dict[str, Any]]) -> dict[str, Any]:
    """Build the PC1->PC2 LLM evidence envelope.

    The harness owns this envelope so LLM roles exchange only released public
    refs, not caller-authored private text, paths, or row-level records.
    """

    return {
        "protocol": PUBLIC_HARNESS_PROTOCOL,
        "sender_role": PUBLIC_HARNESS_SENDER_ROLE,
        "receiver_role": PUBLIC_HARNESS_RECEIVER_ROLE,
        "exchange_type": PUBLIC_HARNESS_EXCHANGE_TYPE,
        "refs": refs,
    }
