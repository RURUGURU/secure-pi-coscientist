from __future__ import annotations

from pi_agent.addons.data_common import count_by, load_manifest, public_analysis_scope, safe_count_metric, safe_count_table
from pi_agent.contracts.cards import SUPPRESSED_COUNT
from pi_agent.contracts.cards import DataAnalysisCard


class DataInventoryAddon:
    name = "data_inventory"

    def run(self, payload: dict[str, object]) -> DataAnalysisCard:
        rows = load_manifest(str(payload["manifest_path"]))
        split_table, split_suppressed = safe_count_table(count_by(rows, "split"), "split")
        label_table, label_suppressed = safe_count_table(count_by(rows, "label"), "label")
        n_rows = safe_count_metric(len(rows))
        total_suppressed = n_rows == SUPPRESSED_COUNT
        summary = (
            "Manifest row count suppressed because the cohort is below the public release threshold."
            if total_suppressed
            else f"{len(rows)} manifest rows summarized without row-level records."
        )
        caveats = ["Small count metrics are suppressed before release."] if total_suppressed else []

        return DataAnalysisCard(
            card_id="data-inventory",
            title="Dataset inventory",
            analysis_type="inventory",
            status="ok",
            summary=summary,
            analysis_scope=public_analysis_scope(payload, id_key="manifest_id", prefix="dataset"),
            metrics={"n_rows": n_rows},
            tables=[
                {"name": "split_counts", "rows": split_table},
                {"name": "label_counts", "rows": label_table},
            ],
            caveats=caveats,
            suppression_applied=total_suppressed or split_suppressed or label_suppressed,
        )
