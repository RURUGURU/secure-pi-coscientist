from __future__ import annotations

from dataclasses import asdict, is_dataclass
import re
import unicodedata
from typing import Any


class PublicReleaseError(ValueError):
    """Raised when a payload is unsafe to release from PC2 to PC1."""


SENSITIVE_KEY_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("patient_key", re.compile(r"patient[_ -]?id", re.IGNORECASE)),
    ("mrn_key", re.compile(r"\bmrn\b", re.IGNORECASE)),
    ("accession_key", re.compile(r"accession", re.IGNORECASE)),
    ("path_key", re.compile(r"(^|_)(path|filename|file_name)$", re.IGNORECASE)),
    ("token_key", re.compile(r"(^|_)(token|api_token|access_token)$", re.IGNORECASE)),
    ("secret_key", re.compile(r"secret", re.IGNORECASE)),
    ("credential_key", re.compile(r"credential", re.IGNORECASE)),
    ("password_key", re.compile(r"(^|_)(password|passwd|pwd)$", re.IGNORECASE)),
    ("authorization_key", re.compile(r"authorization", re.IGNORECASE)),
    ("endpoint_key", re.compile(r"(^|_)(worker_url|base_url|endpoint|url)$", re.IGNORECASE)),
    ("dob_key", re.compile(r"(^|_)(dob|date_of_birth|birth_date|birthdate)$", re.IGNORECASE)),
    ("ssn_key", re.compile(r"\bssn\b", re.IGNORECASE)),
    ("phone_key", re.compile(r"(^|_)(phone|phone_number)$", re.IGNORECASE)),
    ("email_key", re.compile(r"(^|_)e?mail(_address)?$", re.IGNORECASE)),
    ("medical_uid_key", re.compile(r"(study|series|sop)_?uid", re.IGNORECASE)),
)

# Common local-filesystem roots whose presence almost always means a private path
# escaped into a public payload. Patterns deliberately consume the whole token so
# redaction (Sentinel) removes the entire path, not just the prefix.
_PATH_ROOTS = (
    "Users|home|root|mnt|media|data|var|opt|srv|etc|usr|private|tmp|proc|sys|dev"
    "|workspace|run|storage|nas|nfs"
)

SENSITIVE_TEXT_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("patient_id_like", re.compile(r"\bpatient[_ -]?id\b[:\s-]*[A-Za-z0-9_-]{3,}\b", re.IGNORECASE)),
    ("patient_code_like", re.compile(r"\bP\d{3,}\b")),
    ("mrn_like", re.compile(r"\bMRN[:\s-]*[A-Za-z0-9]{4,}\b", re.IGNORECASE)),
    ("accession_like", re.compile(r"\baccession[:\s-]*[A-Za-z0-9_-]{4,}\b", re.IGNORECASE)),
    # Synthetic/study identifier shapes (e.g. "Subject-0042", "specimen9921").
    # Clinical-ID terms only, non-space separator, 4+ digits -> no prose false
    # positives ("case 1234 outcomes", "Study 2024").
    ("study_subject_id_like", re.compile(r"\b(subject|enrollee|specimen)[-_]?\d{4,}\b", re.IGNORECASE)),
    ("unix_absolute_path", re.compile(rf"/(?:{_PATH_ROOTS})/[^\s\"']*", re.IGNORECASE)),
    ("windows_absolute_path", re.compile(r"[A-Za-z]:[\\/][^\s\"']*")),
    ("unc_path", re.compile(r"\\\\[^\\\s\"']+\\[^\s\"']*")),
    ("file_uri", re.compile(r"file://[^\s\"']*", re.IGNORECASE)),
    ("path_traversal", re.compile(r"(^|[\\/])\.\.([\\/]|$)")),
    ("private_artifact_id", re.compile(r"\bprivate[-_][A-Za-z0-9_.:-]+\b", re.IGNORECASE)),
    # Leading run length-bounded to keep the scan linear (no catastrophic
    # backtracking on crafted "a-a-a-...".xyz input).
    ("raw_image_filename", re.compile(r"\b[A-Za-z0-9_-]{1,255}\.(dcm|dicom|nii|nii\.gz|png|jpg|jpeg|tif|tiff)\b", re.IGNORECASE)),
    ("http_url", re.compile(r"https?://[^\s\"']+", re.IGNORECASE)),
    ("bearer_token", re.compile(r"\bbearer\s+[A-Za-z0-9._~+/-]{6,}", re.IGNORECASE)),
    ("authorization_header", re.compile(r"\bauthorization\s*:", re.IGNORECASE)),
    # Structured PHI backstops. Kept deliberately strict (specific shapes) so
    # they do not false-positive on legitimate aggregate counts or timestamps.
    ("us_ssn", re.compile(r"\b\d{3}-\d{2}-\d{4}\b")),
    ("us_phone", re.compile(r"\b\d{3}[-.\s]\d{3}[-.\s]\d{4}\b")),
    ("email_like", re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b")),
    ("dicom_uid_like", re.compile(r"\b\d+(?:\.\d+){4,}\b")),
)

PUBLIC_ARTIFACT_ID_RE = re.compile(r"^pub-[A-Za-z0-9_-]{1,76}$")

# [SECURITY][Risk:High][Scope:release_dos]
# Upper bound on any single public text node (anomalous + a ReDoS / re-scan CPU
# vector) and on validator recursion depth (prevents RecursionError-as-DoS).
MAX_PUBLIC_TEXT_LEN = 20_000
MAX_VALIDATION_DEPTH = 64

# Zero-width / bidi control characters used to hide identifiers from the scanners
# (a zero-width space inside "P<zwsp>12345" still renders "P12345" in a browser).
_OBFUSCATION_CHARS = "".join(
    chr(cp)
    for cp in (
        0x200B, 0x200C, 0x200D, 0x200E, 0x200F,
        0x202A, 0x202B, 0x202C, 0x202D, 0x202E,
        0x2060, 0xFEFF,
    )
)
_OBFUSCATION_RE = re.compile("[" + re.escape(_OBFUSCATION_CHARS) + "]")


def _normalize_for_scan(text: str) -> str:
    # Fast path: NFKC is identity on ASCII and every obfuscation char is
    # non-ASCII (U+200B..U+FEFF), so a pure-ASCII node needs no rewriting. This
    # runs on every string key and value, so it is worth the cheap check.
    if text.isascii():
        return text
    # NFKC folds full-width / compatibility look-alikes back to ASCII; stripping
    # invisible control chars defeats zero-width / bidi evasion of the scanners.
    return _OBFUSCATION_RE.sub("", unicodedata.normalize("NFKC", text))


def is_public_artifact_id(value: str) -> bool:
    return bool(PUBLIC_ARTIFACT_ID_RE.fullmatch(value))


def validate_public_payload(payload: Any) -> None:
    """Reject payloads that are unsafe to release from PC2 to PC1.

    The validator intentionally checks nested dictionaries and lists because
    PHI leaks often hide inside table rows or artifact metadata rather than
    top-level summaries.
    """

    _validate_node(payload, path="$", depth=0)


def to_public_dict(payload: Any) -> dict[str, Any]:
    """Convert a dataclass or dict to a public-safe dictionary."""

    if is_dataclass(payload) and not isinstance(payload, type):
        candidate = asdict(payload)
    elif isinstance(payload, dict):
        candidate = payload
    else:
        raise TypeError(f"Expected dataclass instance or dict, got {type(payload).__name__}")

    validate_public_payload(candidate)
    return candidate


def _validate_node(value: Any, path: str, depth: int = 0) -> None:
    if depth > MAX_VALIDATION_DEPTH:
        raise PublicReleaseError(f"public_release_blocked:max_depth_exceeded:{path}")
    if isinstance(value, dict):
        for key, child in value.items():
            key_text = str(key)
            _validate_key(key_text, f"{path}.{key_text}")
            # [SECURITY][Risk:High][Scope:public_release]
            # Dict keys must be scanned with the same text detectors as values:
            # an attacker can hide an absolute path, URL, token, or P-code in a
            # KEY name (e.g. {"/data/phi.csv": 1}) which the key-name regexes
            # alone would not catch.
            _validate_text(key_text, f"{path}.{key_text}")
            _validate_node(child, f"{path}.{key_text}", depth + 1)
        return

    if isinstance(value, (list, tuple)):
        for index, child in enumerate(value):
            _validate_node(child, f"{path}[{index}]", depth + 1)
        return

    # Public payloads are JSON-shaped; raw byte blobs (e.g. image thumbnails)
    # must never be released because the text scanner cannot inspect them.
    if isinstance(value, (bytes, bytearray, memoryview)):
        raise PublicReleaseError(f"public_release_blocked:bytes_value:{path}")

    if isinstance(value, str):
        _validate_text(value, path)


def _validate_key(key: str, path: str) -> None:
    # [SECURITY][Risk:High][Scope:homoglyph_key]
    # Public payload keys are always ASCII contract names. A non-ASCII key is a
    # confusable-homoglyph evasion (e.g. a Cyrillic "a" in "patient_id") that NFKC
    # does not fold, so reject it outright.
    if not key.isascii():
        raise PublicReleaseError(f"public_release_blocked:non_ascii_key:{path}")
    for name, pattern in SENSITIVE_KEY_PATTERNS:
        if pattern.search(key):
            raise PublicReleaseError(f"public_release_blocked:{name}:{path}")


def _validate_text(text: str, path: str) -> None:
    if len(text) > MAX_PUBLIC_TEXT_LEN:
        raise PublicReleaseError(f"public_release_blocked:oversized_text:{path}")
    scanned = _normalize_for_scan(text)
    for name, pattern in SENSITIVE_TEXT_PATTERNS:
        if pattern.search(scanned):
            raise PublicReleaseError(f"public_release_blocked:{name}:{path}")
