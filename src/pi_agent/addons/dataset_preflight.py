from __future__ import annotations

from pi_agent.addons.data_inventory import DataInventoryAddon
from pi_agent.addons.data_quality import DataQualityAddon
from pi_agent.addons.data_common import public_analysis_scope
from pi_agent.addons.split_leakage import SplitLeakageAddon
from pi_agent.contracts.cards import DataAnalysisCard


class DatasetPreflightAddon:
    name = "dataset_preflight"

    def run(self, payload: dict[str, object]) -> DataAnalysisCard:
        """Run deterministic PC2-local dataset checks before any experiment.

        The addon reads the private manifest through `manifest_path`, but its
        public card only contains aggregate counts and coarse status. This is
        the default `analyze_data` behavior because the PI loop should check
        data quality and leakage before proposing or running experiments.
        """

        inventory = DataInventoryAddon().run(payload).to_public_dict()
        quality = DataQualityAddon().run(payload).to_public_dict()
        leakage = SplitLeakageAddon().run(payload).to_public_dict()

        metrics: dict[str, float | int | str] = {}
        metrics.update(inventory.get("metrics", {}))
        metrics.update(quality.get("metrics", {}))
        metrics.update(leakage.get("metrics", {}))

        leakage_status = str(leakage.get("status", "ok"))
        quality_status = str(quality.get("status", "ok"))
        if leakage_status == "blocked":
            status = "blocked"
            summary = "Blocked because split leakage was detected in aggregate checks."
        elif quality_status != "ok" or leakage_status != "ok":
            status = "needs_review"
            summary = "Dataset preflight found issues that require review before experiments."
        else:
            status = "ok"
            summary = "Dataset preflight passed inventory, quality, and leakage checks."

        caveats = []
        caveats.extend(str(item) for item in quality.get("caveats", []))
        caveats.extend(str(item) for item in leakage.get("caveats", []))

        return DataAnalysisCard(
            card_id="dataset-preflight",
            title="Dataset preflight",
            analysis_type="dataset_preflight",
            status=status,
            summary=summary,
            analysis_scope=public_analysis_scope(payload, id_key="manifest_id", prefix="dataset"),
            metrics=metrics,
            tables=list(inventory.get("tables", [])),
            caveats=caveats,
            suppression_applied=any(
                bool(card.get("suppression_applied", False))
                for card in (inventory, quality, leakage)
            ),
        )
