from __future__ import annotations

from collections import Counter

from pi_agent.addons.data_common import load_manifest, public_analysis_scope, safe_count_metric, safe_count_table
from pi_agent.contracts.cards import SUPPRESSED_COUNT, DataAnalysisCard


class ClassBalanceAddon:
    name = "class_balance"

    def run(self, payload: dict[str, object]) -> DataAnalysisCard:
        rows = load_manifest(str(payload["manifest_path"]))
        label_counts = Counter((row.get("label", "") or "missing") for row in rows)
        label_table, label_suppressed = safe_count_table(dict(sorted(label_counts.items())), "label")
        visible_counts = [count for count in label_counts.values() if count > 0]
        n_rows = safe_count_metric(len(rows))
        n_labels = safe_count_metric(len(visible_counts))
        metrics: dict[str, float | int | str] = {
            "n_rows": n_rows,
            "n_labels": n_labels,
        }
        if visible_counts and not label_suppressed:
            metrics["class_imbalance_ratio"] = round(max(visible_counts) / min(visible_counts), 3)

        caveats = []
        if label_suppressed or n_rows == SUPPRESSED_COUNT or n_labels == SUPPRESSED_COUNT:
            caveats.append("Small label cells are suppressed before release.")
        if "missing" in label_counts:
            caveats.append("Missing labels are counted as an aggregate class.")

        return DataAnalysisCard(
            card_id="class-balance",
            title="Class balance summary",
            analysis_type="class_balance",
            status="ok",
            summary="Released aggregate label distribution and imbalance ratio without row-level records.",
            analysis_scope=public_analysis_scope(payload, id_key="manifest_id", prefix="dataset"),
            metrics=metrics,
            tables=[{"name": "label_distribution", "rows": label_table}],
            caveats=caveats,
            suppression_applied=label_suppressed or n_rows == SUPPRESSED_COUNT or n_labels == SUPPRESSED_COUNT,
        )
