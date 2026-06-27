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
    ("token_key", re.compile(r"(^|_)(token|api_token|access_token|secret)$", re.IGNORECASE)),
    ("authorization_key", re.compile(r"authorization", re.IGNORECASE)),
    ("endpoint_key", re.compile(r"(^|_)(worker_url|base_url|endpoint|url)$", re.IGNORECASE)),
)

SENSITIVE_TEXT_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("patient_id_like", re.compile(r"\bpatient[_ -]?id\b[:\s-]*[A-Za-z0-9_-]{3,}\b", re.IGNORECASE)),
    ("patient_code_like", re.compile(r"\bP\d{3,}\b")),
    # Synthetic/study identifier shapes the keyword patterns above miss, e.g.
    # "Subject-0042", "CASE12345", "specimen 9921". Require 4+ digits so common
    # prose ("case 100 samples") does not match.
    ("study_subject_id_like", re.compile(r"\b(subject|case|enrollee|specimen|record|study)[-_ ]?\d{4,}\b", re.IGNORECASE)),
    ("mrn_like", re.compile(r"\bMRN[:\s-]*[A-Za-z0-9]{4,}\b", re.IGNORECASE)),
    ("accession_like", re.compile(r"\baccession[:\s-]*[A-Za-z0-9_-]{4,}\b", re.IGNORECASE)),
    ("unix_absolute_path", re.compile(r"(/Users/|/home/|/mnt/|/data/|/var/|/tmp/|/opt/|/etc/|/srv/|/root/|/proc/)", re.IGNORECASE)),
    ("windows_absolute_path", re.compile(r"[A-Za-z]:\\[^\s\"']*")),
    ("path_traversal", re.compile(r"(^|[\\/])\.\.([\\/]|$)")),
    ("private_artifact_id", re.compile(r"\bprivate[-_][A-Za-z0-9_.:-]+\b", re.IGNORECASE)),
    ("raw_image_filename", re.compile(r"\b[A-Za-z0-9_-]{1,255}\.(dcm|dicom|nii|nii\.gz|png|jpg|jpeg|tif|tiff)\b", re.IGNORECASE)),
    ("http_url", re.compile(r"https?://[^\s\"']+", re.IGNORECASE)),
    ("bearer_token", re.compile(r"\bbearer\s+[A-Za-z0-9._~+/-]{6,}", re.IGNORECASE)),
    ("authorization_header", re.compile(r"\bauthorization\s*:", re.IGNORECASE)),
)

PUBLIC_ARTIFACT_ID_RE = re.compile(r"^pub-[A-Za-z0-9_-]{1,76}$")

# [SECURITY][Risk:High][Scope:release_dos]
# Upper bound on any single public text node. Public cards/events/reports carry
# short summaries, labels, and captions; a value far larger than this is both
# anomalous for a public-safe payload and a denial-of-service vector for the
# release scanners (a long crafted string can drive regex backtracking, and an
# oversized field re-scanned on every read accumulates CPU on PC1).
MAX_PUBLIC_TEXT_LEN = 20_000

# Zero-width and bidirectional control characters used to hide identifiers from
# the scanners below (a zero-width space inside "P<zwsp>12345" still renders as
# "P12345" in a browser but evades a naive regex).
_OBFUSCATION_CHARS = "".join(
    chr(cp)
    for cp in (
        0x200B, 0x200C, 0x200D, 0x200E, 0x200F,  # zero-width space/non-joiner/joiner, LRM, RLM
        0x202A, 0x202B, 0x202C, 0x202D, 0x202E,  # bidi embeddings / overrides
        0x2060, 0xFEFF,                          # word joiner, zero-width no-break space (BOM)
    )
)
_OBFUSCATION_RE = re.compile("[" + re.escape(_OBFUSCATION_CHARS) + "]")


def _normalize_for_scan(text: str) -> str:
    # NFKC folds full-width / compatibility look-alikes (e.g. fullwidth digits,
    # division slash) back to ASCII, and stripping invisible control characters
    # defeats zero-width / bidi evasion of the PHI/path/token scanners.
    return _OBFUSCATION_RE.sub("", unicodedata.normalize("NFKC", text))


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
            _validate_node(child, f"{path}.{key_text}")
        return

    if isinstance(value, (list, tuple)):
        for index, child in enumerate(value):
            _validate_node(child, f"{path}[{index}]")
        return

    if isinstance(value, str):
        _validate_text(value, path)


def _validate_key(key: str, path: str) -> None:
    for name, pattern in SENSITIVE_KEY_PATTERNS:
        if pattern.search(key):
            raise PublicReleaseError(f"public_release_blocked:{name}:{path}")
    # A dict key is data too: an absolute path, URL, token, or patient id used as
    # a key would otherwise skip the value scanners entirely.
    _validate_text(key, path)


def _validate_text(text: str, path: str) -> None:
    if len(text) > MAX_PUBLIC_TEXT_LEN:
        raise PublicReleaseError(f"public_release_blocked:oversized_text:{path}")
    scanned = _normalize_for_scan(text)
    for name, pattern in SENSITIVE_TEXT_PATTERNS:
        if pattern.search(scanned):
            raise PublicReleaseError(f"public_release_blocked:{name}:{path}")
