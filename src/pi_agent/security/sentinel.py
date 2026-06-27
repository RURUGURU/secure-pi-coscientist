from __future__ import annotations

import re

from pi_agent.schemas.messages import SentinelResult


BLOCK_PATTERNS: tuple[tuple[str, str], ...] = (
    ("mrn_like", r"\bMRN[:\s-]*[A-Za-z0-9]{4,}\b"),
    ("patient_id_like", r"\bpatient[_ -]?id\b[:\s-]*[A-Za-z0-9_-]{3,}\b"),
    ("accession_like", r"\baccession[:\s-]*[A-Za-z0-9_-]{4,}\b"),
    ("local_absolute_path", r"(/Users/|/home/|/mnt/|/data/|/var/|/tmp/|/opt/|/etc/|/srv/|/root/|/proc/|/workspace/|/run/|/media/|/storage/|/nas/|/nfs/|[A-Za-z]:\\)"),
    ("study_subject_id_like", r"\b(subject|enrollee|specimen)[-_]?\d{4,}\b"),
    ("raw_image_filename", r"\b[A-Za-z0-9_-]{1,255}\.(dcm|dicom|nii|nii\.gz|png|jpg|jpeg|tif|tiff)\b"),
)


def inspect_message(content: str) -> SentinelResult:
    """Block patient-like identifiers, raw data paths, and image filenames.

    This MVP intentionally uses deterministic rules. A later Sentinel LLM can
    add semantic review, but rule-based blocking remains the first safety gate.
    """

    blocked: list[str] = []
    redacted = content

    for name, pattern in BLOCK_PATTERNS:
        if re.search(pattern, content, flags=re.IGNORECASE):
            blocked.append(name)
            redacted = re.sub(pattern, "[REDACTED]", redacted, flags=re.IGNORECASE)

    # [AUDIT][Risk:High][Scope:external_review_boundary]
    # In a hospital setting, any suspected identifier or raw path is enough to
    # stop the workflow. The demo mirrors that fail-closed policy.
    if blocked:
        return SentinelResult(
            is_allowed=False,
            blocked_terms=blocked,
            redacted_content=redacted,
            reason="blocked_by_rule_based_sentinel",
        )

    return SentinelResult(
        is_allowed=True,
        blocked_terms=[],
        redacted_content=content,
        reason="no_sensitive_pattern_detected",
    )
