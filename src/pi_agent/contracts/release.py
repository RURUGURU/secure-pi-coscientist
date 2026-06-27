from __future__ import annotations

from dataclasses import asdict, is_dataclass
import re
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
_PATH_ROOTS = "Users|home|root|mnt|media|data|var|opt|srv|etc|usr|private|tmp|proc|sys|dev"

SENSITIVE_TEXT_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("patient_id_like", re.compile(r"\bpatient[_ -]?id\b[:\s-]*[A-Za-z0-9_-]{3,}\b", re.IGNORECASE)),
    ("patient_code_like", re.compile(r"\bP\d{3,}\b")),
    ("mrn_like", re.compile(r"\bMRN[:\s-]*[A-Za-z0-9]{4,}\b", re.IGNORECASE)),
    ("accession_like", re.compile(r"\baccession[:\s-]*[A-Za-z0-9_-]{4,}\b", re.IGNORECASE)),
    ("unix_absolute_path", re.compile(rf"/(?:{_PATH_ROOTS})/[^\s\"']*", re.IGNORECASE)),
    ("windows_absolute_path", re.compile(r"[A-Za-z]:[\\/][^\s\"']*")),
    ("unc_path", re.compile(r"\\\\[^\\\s\"']+\\[^\s\"']*")),
    ("file_uri", re.compile(r"file://[^\s\"']*", re.IGNORECASE)),
    ("path_traversal", re.compile(r"(^|[\\/])\.\.([\\/]|$)")),
    ("private_artifact_id", re.compile(r"\bprivate[-_][A-Za-z0-9_.:-]+\b", re.IGNORECASE)),
    ("raw_image_filename", re.compile(r"\b[A-Za-z0-9_-]+\.(dcm|dicom|nii|nii\.gz|png|jpg|jpeg|tif|tiff)\b", re.IGNORECASE)),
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


def is_public_artifact_id(value: str) -> bool:
    return bool(PUBLIC_ARTIFACT_ID_RE.fullmatch(value))


def validate_public_payload(payload: Any) -> None:
    """Reject payloads that are unsafe to release from PC2 to PC1.

    The validator intentionally checks nested dictionaries and lists because
    PHI leaks often hide inside table rows or artifact metadata rather than
    top-level summaries.
    """

    _validate_node(payload, path="$")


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


def _validate_node(value: Any, path: str) -> None:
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
            _validate_node(child, f"{path}.{key_text}")
        return

    if isinstance(value, (list, tuple)):
        for index, child in enumerate(value):
            _validate_node(child, f"{path}[{index}]")
        return

    # Public payloads are JSON-shaped; raw byte blobs (e.g. image thumbnails)
    # must never be released because the text scanner cannot inspect them.
    if isinstance(value, (bytes, bytearray, memoryview)):
        raise PublicReleaseError(f"public_release_blocked:bytes_value:{path}")

    if isinstance(value, str):
        _validate_text(value, path)


def _validate_key(key: str, path: str) -> None:
    for name, pattern in SENSITIVE_KEY_PATTERNS:
        if pattern.search(key):
            raise PublicReleaseError(f"public_release_blocked:{name}:{path}")


def _validate_text(text: str, path: str) -> None:
    for name, pattern in SENSITIVE_TEXT_PATTERNS:
        if pattern.search(text):
            raise PublicReleaseError(f"public_release_blocked:{name}:{path}")
