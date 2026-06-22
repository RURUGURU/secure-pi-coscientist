from __future__ import annotations

from pi_agent.addons.data_common import has_suppressed_count_metric, load_manifest, public_analysis_scope, safe_count_metric
from pi_agent.contracts.cards import SUPPRESSED_COUNT
from pi_agent.contracts.cards import DataAnalysisCard


class SplitLeakageAddon:
    name = "split_leakage"

    def run(self, payload: dict[str, object]) -> DataAnalysisCard:
        rows = load_manifest(str(payload["manifest_path"]))
        splits_by_patient: dict[str, set[str]] = {}
        splits_by_hash: dict[str, set[str]] = {}

        for row in rows:
            patient_id = row.get("patient_id", "")
            image_hash = row.get("image_hash", "")
            split = row.get("split", "")
            if patient_id:
                splits_by_patient.setdefault(patient_id, set()).add(split)
            if image_hash:
                splits_by_hash.setdefault(image_hash, set()).add(split)

        overlap_patient_count = sum(1 for splits in splits_by_patient.values() if len(splits) > 1)
        duplicate_hash_count = sum(1 for splits in splits_by_hash.values() if len(splits) > 1)
        metrics = {
            "overlap_patient_count": safe_count_metric(overlap_patient_count),
            "cross_split_duplicate_hash_count": safe_count_metric(duplicate_hash_count),
        }
        suppressed = has_suppressed_count_metric(metrics)

        if overlap_patient_count:
            status = "blocked"
            if metrics["overlap_patient_count"] == SUPPRESSED_COUNT:
                summary = "Blocked: patient-level split overlap detected below the public count threshold."
            else:
                summary = f"Blocked: patient-level split overlap detected for {overlap_patient_count} record group(s)."
        elif duplicate_hash_count:
            status = "needs_review"
            if metrics["cross_split_duplicate_hash_count"] == SUPPRESSED_COUNT:
                summary = "Potential duplicate-image leakage detected below the public count threshold."
            else:
                summary = f"Potential duplicate-image leakage detected for {duplicate_hash_count} image hash group(s)."
        else:
            status = "ok"
            summary = "No patient-level or duplicate-hash split leakage detected."

        return DataAnalysisCard(
            card_id="split-leakage",
            title="Split leakage check",
            analysis_type="split_leakage",
            status=status,
            summary=summary,
            analysis_scope=public_analysis_scope(payload, id_key="manifest_id", prefix="dataset"),
            metrics=metrics,
            tables=[],
            caveats=[
                "Identifiers and hashes are counted internally but are never returned in public output.",
                *(
                    ["Small leakage counts are suppressed before release."]
                    if suppressed
                    else []
                ),
            ],
            suppression_applied=suppressed,
        )
