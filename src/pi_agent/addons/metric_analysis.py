from __future__ import annotations

import json
import math
from pathlib import Path

from pi_agent.addons.data_common import public_analysis_scope
from pi_agent.contracts.cards import DataAnalysisCard
from pi_agent.contracts.release import validate_public_payload


class MetricAnalysisAddon:
    name = "metric_analysis"
    expected_metrics = ("auc", "accuracy", "sensitivity", "specificity")

    def run(self, payload: dict[str, object]) -> DataAnalysisCard:
        metrics_path = Path(str(payload["metrics_path"]))
        raw = json.loads(metrics_path.read_text(encoding="utf-8"))
        metrics: dict[str, float | int | str] = {}
        caveats: list[str] = []
        for key in self.expected_metrics:
            if key in raw:
                value = raw[key]
                # [QC][Invariant:metric_value]
                # Public metrics must be finite numeric values. Free-text,
                # booleans, and NaN/Inf would make downstream comparisons
                # misleading and can also echo private runner notes.
                if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                    validate_public_payload(value)
                    caveats.append(f"invalid metric value: {key}")
                    continue
                metrics[key] = value
            else:
                caveats.append(f"missing metric: {key}")
        status = "needs_review" if any(item.startswith("invalid metric value:") for item in caveats) else "ok"

        return DataAnalysisCard(
            card_id="metric-analysis",
            title="Metric analysis",
            analysis_type="metric_analysis",
            status=status,
            summary="Reported only finite numeric metrics present in the runner output; missing or invalid metrics are caveated.",
            analysis_scope=public_analysis_scope(payload, id_key="metrics_id", prefix="metrics"),
            metrics=metrics,
            tables=[],
            caveats=caveats,
            suppression_applied=False,
        )
