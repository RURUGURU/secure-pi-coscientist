from __future__ import annotations

import csv
import math
from pathlib import Path
import re
from typing import Iterable

from pi_agent.contracts.cards import COUNT_SUPPRESSION_THRESHOLD, SUPPRESSED_COUNT


PUBLIC_ANALYSIS_SCOPE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{2,95}$")

# Small-cell suppression threshold bounds. A caller (PC1) may request a stricter
# threshold, but never below the minimum (would expose small cells) nor above the
# maximum (would over-suppress and hide real data behind a privacy-looking veil).
MIN_SUPPRESS_BELOW = 5
MAX_SUPPRESS_BELOW = 100

# Allowlist for values that may be released verbatim as public count-table keys
# (e.g. split/label classes). Single-character class codes like "0"/"1" are
# allowed; anything with spaces or other characters (free-text diagnoses, names,
# "Smith^John", leading-symbol labels) is bucketed instead of leaking raw
# manifest cell values to PC1.
PUBLIC_TABLE_KEY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,63}$")
REDACTED_TABLE_KEY = "other_unreleased"


def clamp_suppress_below(
    requested: object,
    *,
    minimum: int = MIN_SUPPRESS_BELOW,
    maximum: int = MAX_SUPPRESS_BELOW,
) -> int:
    try:
        value = int(requested)
    except (TypeError, ValueError):
        value = minimum
    return min(maximum, max(minimum, value))


def _sanitize_count_keys(counts: dict[str, int]) -> dict[str, int]:
    sanitized: dict[str, int] = {}
    for key, count in counts.items():
        safe_key = key if PUBLIC_TABLE_KEY_RE.fullmatch(str(key)) else REDACTED_TABLE_KEY
        sanitized[safe_key] = sanitized.get(safe_key, 0) + count
    return dict(sorted(sanitized.items()))


def load_manifest(path: str) -> list[dict[str, str]]:
    # utf-8-sig strips a UTF-8 BOM so a leading column header (e.g. "patient_id")
    # is not silently corrupted into "﻿patient_id" by Windows tooling, which
    # would make per-row lookups return empty and defeat leakage/quality checks.
    with Path(path).open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        fieldnames = reader.fieldnames or []
        if len(fieldnames) != len(set(fieldnames)):
            raise ValueError("manifest_has_duplicate_columns")
        return list(reader)


def count_by(rows: Iterable[dict[str, str]], field: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for row in rows:
        value = row.get(field, "") or "missing"
        counts[value] = counts.get(value, 0) + 1
    return dict(sorted(counts.items()))


def safe_count_table(
    counts: dict[str, int],
    key_name: str,
    *,
    suppress_below: int = 5,
) -> tuple[list[dict[str, object]], bool]:
    """Build a public-safe count table.

    If any group is below the suppression threshold, all exact group counts are
    suppressed to avoid complement/differencing reconstruction.
    """

    # Bucket any non-allowlisted (potentially identifying) cell values before
    # they are released as public table keys.
    counts = _sanitize_count_keys(counts)

    has_small_cell = any(0 < count < suppress_below for count in counts.values())
    if has_small_cell:
        return [{key_name: "suppressed", "n": "suppressed"}], True

    return [{key_name: key, "n": count} for key, count in counts.items()], False


def safe_count_metric(
    count: int | float,
    *,
    suppress_below: int = COUNT_SUPPRESSION_THRESHOLD,
) -> int | float | str:
    """Return a public-safe count metric value.

    Accepts ``int`` or ``float`` counts (booleans are not counts) and applies the
    same small-cell suppression to integral floats (e.g. ``3.0``) so a float
    count cannot bypass suppression. Non-finite floats are treated as unsafe and
    suppressed.
    """

    if isinstance(count, bool) or not isinstance(count, (int, float)):
        return SUPPRESSED_COUNT
    if isinstance(count, float) and not math.isfinite(count):
        return SUPPRESSED_COUNT
    if 0 < count < suppress_below:
        return SUPPRESSED_COUNT
    return count


def has_suppressed_count_metric(metrics: dict[str, int | str]) -> bool:
    return any(value == SUPPRESSED_COUNT for value in metrics.values())


def public_analysis_scope(payload: dict[str, object], *, id_key: str, prefix: str) -> str:
    explicit_scope = str(payload.get("analysis_scope", "")).strip()
    if explicit_scope:
        return explicit_scope if PUBLIC_ANALYSIS_SCOPE_RE.fullmatch(explicit_scope) else ""
    public_id = str(payload.get(id_key, "")).strip()
    if not public_id:
        return ""
    candidate = f"{prefix}:{public_id}"
    return candidate if PUBLIC_ANALYSIS_SCOPE_RE.fullmatch(candidate) else ""
