from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from pi_agent.contracts.events import validate_public_event_dict
from pi_agent.contracts.release import PublicReleaseError, validate_public_payload
from pi_agent.contracts.release import to_public_dict


COUNT_SUPPRESSION_THRESHOLD = 5
SUPPRESSED_COUNT = "suppressed"


def _is_count_metric_name(name: str) -> bool:
    return name.startswith("n_") or name.startswith("missing_") or name.endswith("_count")


def _validate_public_count_value(name: str, value: Any, path: str) -> None:
    if value == SUPPRESSED_COUNT:
        return
    if isinstance(value, bool):
        raise PublicReleaseError(f"public_release_blocked:boolean_count:{path}.{name}")
    # [SECURITY][Risk:High][Scope:fail_closed_count]
    # A count-like field must be an int or the literal "suppressed". Any other
    # type (float such as 4.0, numeric string "4", None, list, or dict)
    # previously skipped the small-cell threshold entirely, so a non-int count is
    # itself a release violation at the trust boundary. Fail closed.
    if not isinstance(value, int):
        raise PublicReleaseError(f"public_release_blocked:non_integer_count:{path}.{name}")
    if value < 0:
        raise PublicReleaseError(f"public_release_blocked:negative_count:{path}.{name}")
    # [SECURITY][Risk:High][Scope:small_cell_suppression]
    # Count-like metrics can bypass table-level suppression unless checked at
    # the card boundary. Positive counts below the release threshold must be
    # represented as "suppressed" before PC2 sends them to PC1.
    if 0 < value < COUNT_SUPPRESSION_THRESHOLD:
        raise PublicReleaseError(f"public_release_blocked:small_count:{path}.{name}")


def _validate_public_count_metrics(metrics: Any, path: str) -> None:
    # [SECURITY][Risk:High][Scope:fail_closed_container]
    # A wrong container type (e.g. metrics sent as a list) must not silently skip
    # the count checks below. At the trust boundary a type mismatch is a contract
    # violation, not a no-op.
    if not isinstance(metrics, dict):
        raise PublicReleaseError(f"public_release_blocked:metrics_not_object:{path}")
    for key, value in metrics.items():
        metric_name = str(key)
        if _is_count_metric_name(metric_name):
            _validate_public_count_value(metric_name, value, path)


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
            and isinstance(value, int)
            and not isinstance(value, bool)
            and value > 0
        ):
            return True
    return False


def _validate_public_table_rows(rows: Any, path: str) -> None:
    # [SECURITY][Risk:High][Scope:fail_closed_container]
    # Fail closed on wrong container/element types so suppression cannot be
    # bypassed by sending rows as a dict or a row as a non-object.
    if not isinstance(rows, list):
        raise PublicReleaseError(f"public_release_blocked:rows_not_list:{path}")
    for row_index, row in enumerate(rows):
        if not isinstance(row, dict):
            raise PublicReleaseError(f"public_release_blocked:row_not_object:{path}[{row_index}]")
        if "n" not in row:
            # [SECURITY][Risk:High][Scope:row_level_release]
            # v1 public tables are aggregate count tables only. A table without
            # a count column can carry row-level observations such as case
            # scores even when no PHI regex matches.
            raise PublicReleaseError(f"public_release_blocked:non_aggregate_table:{path}[{row_index}]")
        for key, value in row.items():
            column_name = str(key)
            if column_name == "n" or _is_count_metric_name(column_name):
                _validate_public_count_value(column_name, value, f"{path}[{row_index}]")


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
        elif isinstance(n_value, int) and not isinstance(n_value, bool) and n_value > 0:
            has_visible_count = True
    return has_visible_count and has_suppressed_count


def validate_public_data_analysis_card_payload(payload: dict[str, Any]) -> None:
    """Validate DataAnalysisCard-specific release invariants."""

    metrics = payload.get("metrics", {})
    _validate_public_count_metrics(metrics, "$.metrics")
    _validate_metric_complement_small_cells(metrics, "$.metrics")

    tables = payload.get("tables", [])
    if not isinstance(tables, list):
        raise PublicReleaseError("public_release_blocked:tables_not_list:$.tables")
    for table_index, table in enumerate(tables):
        if not isinstance(table, dict):
            raise PublicReleaseError(f"public_release_blocked:table_not_object:$.tables[{table_index}]")
        _validate_public_table_rows(table.get("rows", []), f"$.tables[{table_index}].rows")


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
        _validate_public_table_rows(rows, f"$.charts[{chart_index}].rows")
        has_mixed_visible_and_suppressed_counts = (
            has_mixed_visible_and_suppressed_counts or _rows_mix_visible_and_suppressed_counts(rows)
        )

    if has_numeric_total and has_mixed_visible_and_suppressed_counts:
        raise PublicReleaseError("public_release_blocked:report_cross_card_small_cell_reconstruction")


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
