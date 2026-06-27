from __future__ import annotations

import json
import math
import re
from pathlib import Path

from pi_agent.addons.data_common import clamp_suppress_below, public_analysis_scope
from pi_agent.contracts.cards import SUPPRESSED_COUNT, DataAnalysisCard
from pi_agent.contracts.release import validate_public_payload


PUBLIC_GROUP_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{1,63}$")


class SubgroupMetricAddon:
    name = "subgroup_metric_analysis"
    expected_metrics = ("auc", "accuracy", "sensitivity", "specificity")
    min_suppress_below = 5

    def run(self, payload: dict[str, object]) -> DataAnalysisCard:
        metrics_path = Path(str(payload["metrics_path"]))
        raw = json.loads(metrics_path.read_text(encoding="utf-8"))
        raw_subgroups = raw.get("subgroups", [])
        if not isinstance(raw_subgroups, list) or not raw_subgroups:
            return DataAnalysisCard(
                card_id="subgroup-metrics",
                title="Subgroup metric summary",
                analysis_type="subgroup_metric_analysis",
                status="needs_review",
                summary="No aggregate subgroup metrics were present in the metrics artifact.",
                analysis_scope=public_analysis_scope(payload, id_key="metrics_id", prefix="metrics"),
                metrics={},
                tables=[],
                caveats=["missing subgroup metrics"],
                suppression_applied=False,
            )

        suppress_below = clamp_suppress_below(
            payload.get("suppress_below", self.min_suppress_below), minimum=self.min_suppress_below
        )
        visible_rows: list[dict[str, object]] = []
        metric_values_by_name: dict[str, list[float]] = {key: [] for key in self.expected_metrics}
        suppressed = False
        caveats: list[str] = []

        for item in raw_subgroups:
            if not isinstance(item, dict):
                caveats.append("invalid subgroup record skipped")
                continue
            group = str(item.get("group", "")).strip()
            n_value = item.get("n")
            if not group or not PUBLIC_GROUP_RE.fullmatch(group):
                caveats.append("invalid public subgroup label skipped")
                continue
            validate_public_payload(group)
            if isinstance(n_value, bool) or not isinstance(n_value, int) or n_value <= 0:
                caveats.append("invalid subgroup count skipped")
                continue
            if n_value < suppress_below:
                suppressed = True
                continue

            row: dict[str, object] = {"subgroup": group, "n": n_value}
            for metric_name in self.expected_metrics:
                value = item.get(metric_name)
                if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                    continue
                rounded = round(float(value), 4)
                row[metric_name] = rounded
                metric_values_by_name[metric_name].append(rounded)
            visible_rows.append(row)

        metrics: dict[str, float | int | str] = {}
        if suppressed:
            visible_rows = [{"subgroup": SUPPRESSED_COUNT, "n": SUPPRESSED_COUNT}]
            caveats.append("Small subgroup cells are suppressed before release.")
        else:
            for metric_name, values in metric_values_by_name.items():
                if len(values) >= 2:
                    metrics[f"{metric_name}_max_gap"] = round(max(values) - min(values), 4)

        status = "ok" if visible_rows else "needs_review"
        return DataAnalysisCard(
            card_id="subgroup-metrics",
            title="Subgroup metric summary",
            analysis_type="subgroup_metric_analysis",
            status=status,
            summary="Released aggregate subgroup metric gaps without row-level records or private subgroup members.",
            analysis_scope=public_analysis_scope(payload, id_key="metrics_id", prefix="metrics"),
            metrics=metrics,
            tables=[{"name": "subgroup_metrics", "rows": visible_rows}] if visible_rows else [],
            caveats=caveats,
            suppression_applied=suppressed,
        )
