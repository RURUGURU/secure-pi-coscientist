from __future__ import annotations

import re

from pi_agent.schemas.messages import SentinelResult


# Kept intentionally as a SUPERSET of the public release text patterns
# (pi_agent.contracts.release.SENSITIVE_TEXT_PATTERNS): anything the release
# validator would block must also be redactable in the audit trace. Path
# patterns consume the whole token so redaction removes the full path, not just
# its prefix. The raw image-filename leading run is length-bounded to keep the
# scan linear (no catastrophic backtracking on crafted input).
BLOCK_PATTERNS: tuple[tuple[str, str], ...] = (
    ("mrn_like", r"\bMRN[:\s-]*[A-Za-z0-9]{4,}\b"),
    ("patient_id_like", r"\bpatient[_ -]?id\b[:\s-]*[A-Za-z0-9_-]{3,}\b"),
    ("patient_code_like", r"\bP\d{3,}\b"),
    ("accession_like", r"\baccession[:\s-]*[A-Za-z0-9_-]{4,}\b"),
    ("study_subject_id_like", r"\b(subject|enrollee|specimen)[-_]?\d{4,}\b"),
    ("local_absolute_path", r"/(?:Users|home|root|mnt|media|data|var|opt|srv|etc|usr|private|tmp|proc|sys|dev|workspace|run|storage|nas|nfs)/[^\s\"']*"),
    ("windows_absolute_path", r"[A-Za-z]:[\\/][^\s\"']*"),
    ("unc_path", r"\\\\[^\\\s\"']+\\[^\s\"']*"),
    ("file_uri", r"file://[^\s\"']*"),
    ("path_traversal", r"(?:^|[\\/])\.\.(?:[\\/]|$)"),
    ("private_artifact_id", r"\bprivate[-_][A-Za-z0-9_.:-]+\b"),
    ("raw_image_filename", r"\b[A-Za-z0-9_-]{1,255}\.(dcm|dicom|nii|nii\.gz|png|jpg|jpeg|tif|tiff)\b"),
    ("http_url", r"https?://[^\s\"']+"),
    ("bearer_token", r"\bbearer\s+[A-Za-z0-9._~+/-]{6,}"),
    ("authorization_header", r"\bauthorization\s*:"),
    # Structured PHI backstops mirrored from
    # pi_agent.contracts.release.SENSITIVE_TEXT_PATTERNS so the audit trace can
    # redact anything the release validator would block.
    ("us_ssn", r"\b\d{3}-\d{2}-\d{4}\b"),
    ("us_phone", r"\b\d{3}[-.\s]\d{3}[-.\s]\d{4}\b"),
    ("email_like", r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b"),
    ("dicom_uid_like", r"\b\d+(?:\.\d+){4,}\b"),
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
