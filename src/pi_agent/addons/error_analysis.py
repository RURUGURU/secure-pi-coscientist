from __future__ import annotations

from pi_agent.addons.data_common import public_analysis_scope, safe_count_table
from pi_agent.contracts.cards import DataAnalysisCard


class ErrorAnalysisAddon:
    name = "error_analysis"
    min_suppress_below = 5

    def run(self, payload: dict[str, object]) -> DataAnalysisCard:
        false_positive_count = int(payload.get("false_positive_count", 0))
        false_negative_count = int(payload.get("false_negative_count", 0))
        requested_suppress_below = int(payload.get("suppress_below", self.min_suppress_below))
        # [SECURITY][Risk:High][Scope:small_cell_suppression]
        # PC1 may request an error summary, but it must not be able to lower
        # the privacy threshold and reveal small aggregate cells by setting
        # `suppress_below=1` or `0`.
        suppress_below = max(self.min_suppress_below, requested_suppress_below)
        counts = {
            "false_positive": false_positive_count,
            "false_negative": false_negative_count,
        }
        table, suppressed = safe_count_table(counts, "error_type", suppress_below=suppress_below)

        metrics: dict[str, int] = {}
        if not suppressed:
            metrics = {
                "false_positive_count": false_positive_count,
                "false_negative_count": false_negative_count,
            }

        return DataAnalysisCard(
            card_id="error-analysis",
            title="Error analysis",
            analysis_type="error_analysis",
            status="ok",
            summary="Returned aggregate error counts only; raw images and filenames are not included.",
            analysis_scope=public_analysis_scope(payload, id_key="error_id", prefix="errors"),
            metrics=metrics,
            tables=[{"name": "error_counts", "rows": table}],
            caveats=["Small-cell counts are suppressed to prevent differencing."] if suppressed else [],
            suppression_applied=suppressed,
        )
