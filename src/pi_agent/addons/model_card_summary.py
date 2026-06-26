from __future__ import annotations

import json
import math
from pathlib import Path

from pi_agent.addons.data_common import count_by, load_manifest, public_analysis_scope, safe_count_metric
from pi_agent.contracts.cards import SUPPRESSED_COUNT, DataAnalysisCard
from pi_agent.contracts.release import validate_public_payload


class ModelCardSummaryAddon:
    name = "model_card_summary"
    expected_metrics = ("auc", "accuracy", "sensitivity", "specificity")

    def run(self, payload: dict[str, object]) -> DataAnalysisCard:
        rows = load_manifest(str(payload["manifest_path"]))
        metrics_path = Path(str(payload["metrics_path"]))
        raw_metrics = json.loads(metrics_path.read_text(encoding="utf-8"))
        split_counts = count_by(rows, "split")
        label_counts = count_by(rows, "label")
        metrics: dict[str, float | int | str] = {
            "n_rows": safe_count_metric(len(rows)),
            "n_splits": safe_count_metric(len(split_counts)),
            "n_labels": safe_count_metric(len(label_counts)),
        }
        caveats: list[str] = [
            "This is a public demo model-card summary, not clinical validation.",
            "Only aggregate manifest and metric values are released.",
        ]

        for key in self.expected_metrics:
            if key not in raw_metrics:
                caveats.append(f"missing metric: {key}")
                continue
            value = raw_metrics[key]
            # [QC][Invariant:metric_value]
            # The model-card summary is shown directly in the UI/report, so it
            # must only carry finite numeric metrics and must not echo private
            # runner notes or JSON strings from PC2.
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                validate_public_payload(value)
                caveats.append(f"invalid metric value: {key}")
                continue
            metrics[key] = value

        status = "needs_review" if any(item.startswith("invalid metric value:") for item in caveats) else "ok"
        suppression_applied = any(value == SUPPRESSED_COUNT for value in metrics.values())

        return DataAnalysisCard(
            card_id="model-card-summary",
            title="Model card summary",
            analysis_type="model_card_summary",
            status=status,
            summary="Drafted a public model-card style summary from aggregate dataset and metric cards.",
            analysis_scope=public_analysis_scope(payload, id_key="manifest_id", prefix="dataset"),
            metrics=metrics,
            tables=[],
            caveats=caveats,
            suppression_applied=suppression_applied,
        )
