from __future__ import annotations

import csv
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

# Leading characters a spreadsheet may interpret as a formula if a label is
# later exported to CSV and opened in Excel/Sheets.
_FORMULA_TRIGGERS = ("=", "+", "-", "@", "\t", "\r", "\n")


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


def neutralize_cell_label(value: object) -> str:
    """Neutralize CSV/spreadsheet formula injection in a public table label."""

    text = str(value)
    if text[:1] in _FORMULA_TRIGGERS:
        return "'" + text
    return text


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

    has_small_cell = any(0 < count < suppress_below for count in counts.values())
    if has_small_cell:
        return [{key_name: "suppressed", "n": "suppressed"}], True

    # NOTE: labels are returned verbatim into the public card JSON (not mutated).
    # Formula-injection neutralization (neutralize_cell_label) belongs on a CSV
    # export boundary, not here, so JSON values such as "-1" are not corrupted.
    return [{key_name: key, "n": count} for key, count in counts.items()], False


def safe_count_metric(count: int, *, suppress_below: int = COUNT_SUPPRESSION_THRESHOLD) -> int | str:
    """Return a public-safe count metric value."""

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
