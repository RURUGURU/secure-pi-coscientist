from __future__ import annotations

from dataclasses import dataclass, field
import math
from typing import Any

from pi_agent.contracts.events import validate_public_event_dict
from pi_agent.contracts.release import PublicReleaseError, validate_public_payload
from pi_agent.contracts.release import to_public_dict


COUNT_SUPPRESSION_THRESHOLD = 5
SUPPRESSED_COUNT = "suppressed"


def _is_count_metric_name(name: str) -> bool:
    return name.startswith("n_") or name.startswith("missing_") or name.endswith("_count")


# Positive schema for public count-table rows. Every emitted addon row is built
# from exactly these columns (see addons/: data_inventory, class_balance,
# error_analysis, subgroup_metrics, data_common.safe_count_table):
#   - a count column "n" (and any *_count / n_* / missing_* count column),
#   - at most one categorical key column whose VALUE is allowlisted,
#   - whitelisted numeric metric columns.
_PUBLIC_TABLE_CATEGORICAL_COLUMNS: frozenset[str] = frozenset(
    {"subgroup", "split", "label", "error_type", "class", "group"}
)
_PUBLIC_TABLE_NUMERIC_METRIC_COLUMNS: frozenset[str] = frozenset(
    {"auc", "accuracy", "sensitivity", "specificity"}
)

# Total-like metric names used to detect complement/differencing small cells.
_TOTAL_METRIC_NAMES = (
    "n_rows",
    "n_total",
    "n_samples",
    "n_records",
    "n_patients",
    "n_cases",
    "n_examples",
    "n_subjects",
    "n_observations",
)


def _public_table_key_value_is_allowed(value: Any) -> bool:
    if value == SUPPRESSED_COUNT:
        return True
    if not isinstance(value, str):
        return False
    # Lazy import avoids the release<-cards / cards<-data_common import cycle.
    from pi_agent.addons.data_common import PUBLIC_TABLE_KEY_RE

    return bool(PUBLIC_TABLE_KEY_RE.fullmatch(value))


def _validate_public_count_value(name: str, value: Any, path: str) -> None:
    if value == SUPPRESSED_COUNT:
        return
    if isinstance(value, bool):
        raise PublicReleaseError(f"public_release_blocked:boolean_count:{path}.{name}")
    if isinstance(value, (int, float)):
        # [SECURITY][Risk:High][Scope:small_cell_suppression]
        # Float counts (e.g. 3.0, 2.0) get the same small-cell policy as ints so a
        # count serialized as a float cannot bypass suppression. NaN/Inf are
        # rejected outright as non-aggregate values.
        if isinstance(value, float) and not math.isfinite(value):
            raise PublicReleaseError(f"public_release_blocked:non_finite_count:{path}.{name}")
        if value < 0:
            raise PublicReleaseError(f"public_release_blocked:negative_count:{path}.{name}")
        if 0 < value < COUNT_SUPPRESSION_THRESHOLD:
            raise PublicReleaseError(f"public_release_blocked:small_count:{path}.{name}")
        return
    # [SECURITY][Risk:High][Scope:fail_closed_count]
    # A count must be an int/float or the literal "suppressed". Any other type
    # (numeric string "4", None, list, dict) is a release violation, not a no-op.
    raise PublicReleaseError(f"public_release_blocked:non_numeric_count:{path}.{name}")


def _validate_public_count_metrics(metrics: Any, path: str) -> None:
    # Permissive on type here (the generic recursive scan pre-checks the type);
    # the card/report validators below fail closed on a wrong container type.
    if not isinstance(metrics, dict):
        return
    for key, value in metrics.items():
        metric_name = str(key)
        if _is_count_metric_name(metric_name):
            _validate_public_count_value(metric_name, value, path)


def _validate_metric_complement_small_cells(metrics: Any, path: str) -> None:
    # [SECURITY][Risk:High][Scope:complement_differencing]
    # When a total (n_rows/n_total/...) and a missing_* count are both released as
    # visible integers, the complement total - missing_X = records that HAVE field
    # X can be a protected small cell even though both endpoints clear the
    # threshold (e.g. n_rows=100, missing_label=98 -> only 2 labeled rows).
    if not isinstance(metrics, dict):
        return
    missing = {
        str(k): v
        for k, v in metrics.items()
        if str(k).startswith("missing_") and isinstance(v, int) and not isinstance(v, bool)
    }
    if not missing:
        return
    for total_name in _TOTAL_METRIC_NAMES:
        total = metrics.get(total_name)
        if isinstance(total, bool) or not isinstance(total, int):
            continue
        for name, value in missing.items():
            present = total - value
            if 0 < present < COUNT_SUPPRESSION_THRESHOLD:
                raise PublicReleaseError(f"public_release_blocked:complement_small_cell:{path}.{name}")


def _has_numeric_public_count_metric(metrics: Any) -> bool:
    if not isinstance(metrics, dict):
        return False
    for key, value in metrics.items():
        metric_name = str(key)
        if (
            _is_count_metric_name(metric_name)
            and isinstance(value, (int, float))
            and not isinstance(value, bool)
            and not (isinstance(value, float) and not math.isfinite(value))
            and value > 0
        ):
            return True
    return False


def _validate_public_table_rows(rows: Any, path: str) -> None:
    # Permissive on container type here (the generic scan pre-checks). The
    # card/report validators below fail closed on a non-list rows container.
    if not isinstance(rows, list):
        return
    for row_index, row in enumerate(rows):
        if not isinstance(row, dict):
            # A non-dict row carries no columns to leak structurally; any string
            # content is still caught by the regex text scan in validate_public_payload.
            continue
        row_path = f"{path}[{row_index}]"
        if "n" not in row:
            # [SECURITY][Risk:High][Scope:row_level_release]
            # v1 public tables are aggregate count tables only. A table without
            # a count column can carry row-level observations such as case
            # scores even when no PHI regex matches.
            raise PublicReleaseError(f"public_release_blocked:non_aggregate_table:{row_path}")
        # [SECURITY][Risk:High][Scope:row_level_release]
        # Positive (allowlist) schema: reject any column that is not a count, a
        # known categorical key with an allowlisted value, or a whitelisted
        # numeric metric. This blocks free-text columns (e.g. raw notes, case
        # ids) that no PHI regex happens to match.
        for key, value in row.items():
            column_name = str(key)
            if column_name == "n" or _is_count_metric_name(column_name):
                _validate_public_count_value(column_name, value, row_path)
                continue
            if column_name in _PUBLIC_TABLE_CATEGORICAL_COLUMNS:
                if not _public_table_key_value_is_allowed(value):
                    raise PublicReleaseError(
                        f"public_release_blocked:non_public_table_key_value:{row_path}.{column_name}"
                    )
                continue
            if column_name in _PUBLIC_TABLE_NUMERIC_METRIC_COLUMNS:
                if value == SUPPRESSED_COUNT:
                    continue
                if isinstance(value, bool) or not isinstance(value, (int, float)):
                    raise PublicReleaseError(
                        f"public_release_blocked:non_numeric_table_metric:{row_path}.{column_name}"
                    )
                if isinstance(value, float) and not math.isfinite(value):
                    raise PublicReleaseError(
                        f"public_release_blocked:non_finite_table_metric:{row_path}.{column_name}"
                    )
                continue
            raise PublicReleaseError(
                f"public_release_blocked:unexpected_table_column:{row_path}.{column_name}"
            )


def _rows_mix_visible_and_suppressed_counts(rows: Any) -> bool:
    if not isinstance(rows, list):
        return False
    has_visible_count = False
    has_suppressed_count = False
    for row in rows:
        if not isinstance(row, dict):
            continue
        n_value = row.get("n")
        if n_value == SUPPRESSED_COUNT:
            has_suppressed_count = True
        elif (
            isinstance(n_value, (int, float))
            and not isinstance(n_value, bool)
            and not (isinstance(n_value, float) and not math.isfinite(n_value))
            and n_value > 0
        ):
            has_visible_count = True
    return has_visible_count and has_suppressed_count


def validate_public_data_analysis_card_payload(payload: dict[str, Any]) -> None:
    """Validate DataAnalysisCard-specific release invariants."""

    metrics = payload.get("metrics", {})
    # [SECURITY][Risk:High][Scope:fail_closed_container]
    # A wrong container type must not silently skip the count/suppression checks.
    if not isinstance(metrics, dict):
        raise PublicReleaseError("public_release_blocked:metrics_not_object:$.metrics")
    _validate_public_count_metrics(metrics, "$.metrics")
    _validate_metric_complement_small_cells(metrics, "$.metrics")

    tables = payload.get("tables", [])
    if not isinstance(tables, list):
        raise PublicReleaseError("public_release_blocked:tables_not_list:$.tables")
    for table_index, table in enumerate(tables):
        if not isinstance(table, dict):
            raise PublicReleaseError(f"public_release_blocked:table_not_object:$.tables[{table_index}]")
        rows = table.get("rows", [])
        if not isinstance(rows, list):
            raise PublicReleaseError(f"public_release_blocked:rows_not_list:$.tables[{table_index}].rows")
        _validate_public_table_rows(rows, f"$.tables[{table_index}].rows")


def validate_public_report_card_payload(payload: dict[str, Any]) -> None:
    """Validate PublicReportCard-specific release invariants."""

    validate_public_payload(payload)
    has_numeric_total = False
    sections = payload.get("sections", [])
    if not isinstance(sections, list):
        raise PublicReleaseError("public_release_blocked:sections_not_list:$.sections")
    for section_index, section in enumerate(sections):
        if not isinstance(section, dict):
            raise PublicReleaseError(f"public_release_blocked:section_not_object:$.sections[{section_index}]")
        metrics = section.get("metrics", {})
        if not isinstance(metrics, dict):
            raise PublicReleaseError(f"public_release_blocked:metrics_not_object:$.sections[{section_index}].metrics")
        _validate_public_count_metrics(metrics, f"$.sections[{section_index}].metrics")
        _validate_metric_complement_small_cells(metrics, f"$.sections[{section_index}].metrics")
        has_numeric_total = has_numeric_total or _has_numeric_public_count_metric(metrics)
        # [SECURITY][Risk:High][Scope:report_boundary]
        # PC1 must not trust a remote worker's final report blindly. Report
        # sections can mirror DataAnalysisCard fields, so count-like metrics
        # need the same small-cell release policy at the PC1 receive boundary.

    charts = payload.get("charts", [])
    has_mixed_visible_and_suppressed_counts = False
    if not isinstance(charts, list):
        raise PublicReleaseError("public_release_blocked:charts_not_list:$.charts")
    for chart_index, chart in enumerate(charts):
        if not isinstance(chart, dict):
            raise PublicReleaseError(f"public_release_blocked:chart_not_object:$.charts[{chart_index}]")
        rows = chart.get("rows", [])
        if not isinstance(rows, list):
            raise PublicReleaseError(f"public_release_blocked:rows_not_list:$.charts[{chart_index}].rows")
        _validate_public_table_rows(rows, f"$.charts[{chart_index}].rows")
        has_mixed_visible_and_suppressed_counts = (
            has_mixed_visible_and_suppressed_counts or _rows_mix_visible_and_suppressed_counts(rows)
        )

    if has_numeric_total and has_mixed_visible_and_suppressed_counts:
        raise PublicReleaseError("public_release_blocked:report_cross_card_small_cell_reconstruction")


def _scan_release_invariants(value: Any, path: str) -> None:
    """Recursively apply count + table-row invariants at any depth.

    This complements the regex text scan in
    :func:`pi_agent.contracts.release.validate_public_payload` by enforcing the
    structural (small-cell / positive-schema) rules wherever a ``metrics`` dict
    or ``rows``/``tables`` structure appears, regardless of nesting.
    """

    if isinstance(value, dict):
        metrics = value.get("metrics")
        if isinstance(metrics, dict):
            _validate_public_count_metrics(metrics, f"{path}.metrics")
            _validate_metric_complement_small_cells(metrics, f"{path}.metrics")

        rows = value.get("rows")
        if isinstance(rows, list):
            _validate_public_table_rows(rows, f"{path}.rows")

        tables = value.get("tables")
        if isinstance(tables, list):
            for table_index, table in enumerate(tables):
                if isinstance(table, dict):
                    table_rows = table.get("rows")
                    if isinstance(table_rows, list):
                        _validate_public_table_rows(
                            table_rows, f"{path}.tables[{table_index}].rows"
                        )

        for key, child in value.items():
            _scan_release_invariants(child, f"{path}.{key}")
        return

    if isinstance(value, (list, tuple)):
        for index, child in enumerate(value):
            _scan_release_invariants(child, f"{path}[{index}]")


def validate_public_release(payload: Any) -> None:
    """Unified PC2->PC1 release chokepoint.

    Runs the regex/text release validator AND a generic recursive structural
    scan so that small-cell count suppression and the positive table-row schema
    are enforced for any ``metrics``/``rows``/``tables`` found at any depth, not
    only on the top-level card/report shapes. Raises :class:`PublicReleaseError`
    on any violation.

    Lives in ``cards`` (not ``release``) to avoid the release<-cards import
    cycle, but is the single function callers should use to gate a release.
    """

    validate_public_payload(payload)
    _scan_release_invariants(payload, "$")


@dataclass(frozen=True)
class PrivateWorkerResult:
    """PC2-only worker result.

    Instances of this class must not be serialized to PC1. Convert to a public
    card/event through a release validator first.
    """

    command: str
    status: str
    private_payload: dict[str, Any] = field(default_factory=dict)
    private_artifact_ids: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class PublicArtifactRef:
    """Opaque public artifact reference safe for PC1."""

    artifact_id: str
    artifact_type: str
    display_name: str


@dataclass(frozen=True)
class DataAnalysisCard:
    """Validated public data-analysis card released from PC2 to PC1."""

    card_id: str
    title: str
    analysis_type: str
    status: str
    summary: str
    analysis_scope: str = ""
    metrics: dict[str, float | int | str] = field(default_factory=dict)
    tables: list[dict[str, Any]] = field(default_factory=list)
    caveats: list[str] = field(default_factory=list)
    suppression_applied: bool = False

    def to_public_dict(self) -> dict[str, Any]:
        public = to_public_dict(self)
        validate_public_data_analysis_card_payload(public)
        return public


@dataclass(frozen=True)
class PublicReportCard:
    """Final public report assembled only from validated public cards."""

    report_id: str
    title: str
    status: str
    summary: str
    sections: list[dict[str, Any]] = field(default_factory=list)
    source_card_ids: list[str] = field(default_factory=list)
    charts: list[dict[str, Any]] = field(default_factory=list)
    caveats: list[str] = field(default_factory=list)

    def to_public_dict(self) -> dict[str, Any]:
        public = to_public_dict(self)
        validate_public_report_card_payload(public)
        return public


@dataclass(frozen=True)
class PublicEventEnvelope:
    """Validated public event returned to PC1."""

    event_id: str
    goal_id: str
    seq: int
    event_type: str
    public_payload: dict[str, Any] = field(default_factory=dict)
    artifact_refs: list[PublicArtifactRef] = field(default_factory=list)

    def to_public_dict(self) -> dict[str, Any]:
        public = to_public_dict(self)
        validate_public_event_dict(public)
        return public
