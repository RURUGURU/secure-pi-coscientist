from __future__ import annotations

from pi_agent.addons.data_common import has_suppressed_count_metric, load_manifest, public_analysis_scope, safe_count_metric
from pi_agent.contracts.cards import DataAnalysisCard


class DataQualityAddon:
    name = "data_quality"
    required_fields = {
        "patient_id": "missing_subject_key",
        "image_path": "missing_image_ref",
        "image_hash": "missing_image_hash",
        "split": "missing_split",
        "label": "missing_label",
    }

    def run(self, payload: dict[str, object]) -> DataAnalysisCard:
        rows = load_manifest(str(payload["manifest_path"]))
        raw_missing_counts = {}
        for private_field, public_metric in self.required_fields.items():
            raw_missing_counts[public_metric] = sum(1 for row in rows if not row.get(private_field))
        metrics = {key: safe_count_metric(count) for key, count in raw_missing_counts.items()}
        suppressed = has_suppressed_count_metric(metrics)
        status = "ok" if all(count == 0 for count in raw_missing_counts.values()) else "needs_review"
        return DataAnalysisCard(
            card_id="data-quality",
            title="Data quality check",
            analysis_type="data_quality",
            status=status,
            summary="Checked required manifest fields without exposing row-level records.",
            analysis_scope=public_analysis_scope(payload, id_key="manifest_id", prefix="dataset"),
            metrics=metrics,
            tables=[],
            caveats=["Small missing-field counts are suppressed before release."] if suppressed else [],
            suppression_applied=suppressed,
        )
