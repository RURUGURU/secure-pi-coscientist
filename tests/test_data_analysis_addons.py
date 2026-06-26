from __future__ import annotations

import importlib.util
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from pi_agent.addons.class_balance import ClassBalanceAddon
from pi_agent.addons.data_inventory import DataInventoryAddon
from pi_agent.addons.dataset_preflight import DatasetPreflightAddon
from pi_agent.addons.data_quality import DataQualityAddon
from pi_agent.addons.error_analysis import ErrorAnalysisAddon
from pi_agent.addons.metric_analysis import MetricAnalysisAddon
from pi_agent.addons.model_card_summary import ModelCardSummaryAddon
from pi_agent.addons.report_finalizer import ReportFinalizerAddon
from pi_agent.addons.split_leakage import SplitLeakageAddon
from pi_agent.addons.subgroup_metrics import SubgroupMetricAddon
from pi_agent.contracts.release import PublicReleaseError


class DataAnalysisAddonTests(unittest.TestCase):
    def test_capability_authoring_example_returns_public_card(self) -> None:
        root = Path(__file__).resolve().parents[1]
        example_path = root / "examples" / "capabilities" / "example_public_summary_capability.py"
        spec = importlib.util.spec_from_file_location("example_public_summary_capability", example_path)
        self.assertIsNotNone(spec)
        self.assertIsNotNone(spec.loader)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)

        card = module.ExamplePublicSummaryCapability().run(
            {"dataset_label": "retinamnist-public", "n_public_groups": 6}
        )
        public = card.to_public_dict()

        self.assertEqual("example-public-summary", public["card_id"])
        self.assertEqual("ok", public["status"])
        self.assertEqual(6, public["metrics"]["n_public_groups"])
        self.assertNotIn("manifest_path", str(public))
        self.assertNotIn("metrics_path", str(public))

    def test_dataset_preflight_combines_inventory_quality_and_leakage(self) -> None:
        with TemporaryDirectory() as temp_dir:
            manifest = Path(temp_dir) / "manifest.csv"
            manifest.write_text(
                "patient_id,image_path,image_hash,split,label\n"
                "P12345,/data/fundus/a.png,h1,train,0\n"
                "P12345,/data/fundus/b.png,h2,val,\n",
                encoding="utf-8",
            )

            card = DatasetPreflightAddon().run({"manifest_path": str(manifest)})
            public = card.to_public_dict()

            self.assertEqual("blocked", public["status"])
            self.assertEqual("suppressed", public["metrics"]["n_rows"])
            self.assertEqual("suppressed", public["metrics"]["missing_label"])
            self.assertEqual("suppressed", public["metrics"]["overlap_patient_count"])
            self.assertEqual("dataset_preflight", public["analysis_type"])
            self.assertTrue(public["suppression_applied"])
            self.assertNotIn("P12345", str(public))
            self.assertNotIn("/data/fundus", str(public))
            self.assertNotIn("patient_id", str(public))
            self.assertNotIn("record group(s)", public["summary"])

    def test_dataset_preflight_records_public_analysis_scope_from_manifest_id(self) -> None:
        with TemporaryDirectory() as temp_dir:
            manifest = Path(temp_dir) / "manifest.csv"
            manifest.write_text(
                "patient_id,image_path,image_hash,split,label\n"
                "P12345,/data/fundus/a.png,h1,train,0\n"
                "P99999,/data/fundus/b.png,h2,val,1\n",
                encoding="utf-8",
            )

            public = DatasetPreflightAddon().run(
                {"manifest_path": str(manifest), "manifest_id": "fundus-v1"}
            ).to_public_dict()

            self.assertEqual("dataset:fundus-v1", public["analysis_scope"])
            self.assertNotIn(str(manifest), str(public))

    def test_inventory_returns_counts_without_private_rows(self) -> None:
        with TemporaryDirectory() as temp_dir:
            manifest = Path(temp_dir) / "manifest.csv"
            manifest.write_text(
                "patient_id,image_path,image_hash,split,label\n"
                "P12345,/data/fundus/P12345.png,h1,train,0\n"
                "P99999,/data/fundus/P99999.png,h2,val,1\n",
                encoding="utf-8",
            )

            card = DataInventoryAddon().run({"manifest_path": str(manifest)})
            public = card.to_public_dict()

            self.assertEqual(public["status"], "ok")
            self.assertEqual(public["metrics"]["n_rows"], "suppressed")
            self.assertTrue(public["suppression_applied"])
            self.assertNotIn("P12345", str(public))
            self.assertNotIn("/data/fundus", str(public))
            self.assertNotIn("patient_id", str(public))

    def test_inventory_suppresses_small_split_and_label_cells(self) -> None:
        with TemporaryDirectory() as temp_dir:
            manifest = Path(temp_dir) / "manifest.csv"
            manifest.write_text(
                "patient_id,image_path,image_hash,split,label\n"
                "P12345,/data/fundus/P12345.png,h1,train,0\n"
                "P99999,/data/fundus/P99999.png,h2,val,1\n",
                encoding="utf-8",
            )

            public = DataInventoryAddon().run({"manifest_path": str(manifest)}).to_public_dict()

            self.assertTrue(public["suppression_applied"])
            self.assertIn({"split": "suppressed", "n": "suppressed"}, public["tables"][0]["rows"])
            self.assertIn({"label": "suppressed", "n": "suppressed"}, public["tables"][1]["rows"])
            self.assertNotIn("val", str(public))
            self.assertNotIn("P12345", str(public))

    def test_data_quality_reports_missing_field_counts_only(self) -> None:
        with TemporaryDirectory() as temp_dir:
            manifest = Path(temp_dir) / "manifest.csv"
            manifest.write_text(
                "patient_id,image_path,image_hash,split,label\n"
                "P12345,/data/fundus/P12345.png,h1,train,\n"
                "P99999,,h2,val,1\n",
                encoding="utf-8",
            )

            card = DataQualityAddon().run({"manifest_path": str(manifest)})
            public = card.to_public_dict()

            self.assertEqual(public["status"], "needs_review")
            self.assertEqual(public["metrics"]["missing_label"], "suppressed")
            self.assertEqual(public["metrics"]["missing_image_ref"], "suppressed")
            self.assertTrue(public["suppression_applied"])
            self.assertNotIn("P12345", str(public))
            self.assertNotIn("patient_id", str(public))
            self.assertNotIn("/data/fundus", str(public))

    def test_patient_overlap_blocks_without_exposing_patient_id(self) -> None:
        with TemporaryDirectory() as temp_dir:
            manifest = Path(temp_dir) / "manifest.csv"
            manifest.write_text(
                "patient_id,image_path,image_hash,split,label\n"
                "P12345,/data/fundus/a.png,h1,train,0\n"
                "P12345,/data/fundus/b.png,h2,val,1\n",
                encoding="utf-8",
            )

            card = SplitLeakageAddon().run({"manifest_path": str(manifest)})
            public = card.to_public_dict()

            self.assertEqual(public["status"], "blocked")
            self.assertEqual(public["metrics"]["overlap_patient_count"], "suppressed")
            self.assertTrue(public["suppression_applied"])
            self.assertNotIn("P12345", str(public))
            self.assertNotIn("/data/fundus", str(public))
            self.assertNotIn("1 record", str(public))

    def test_duplicate_hash_cross_split_is_needs_review_without_paths(self) -> None:
        with TemporaryDirectory() as temp_dir:
            manifest = Path(temp_dir) / "manifest.csv"
            manifest.write_text(
                "patient_id,image_path,image_hash,split,label\n"
                "P12345,/data/fundus/a.png,h-shared,train,0\n"
                "P99999,/data/fundus/b.png,h-shared,test,1\n",
                encoding="utf-8",
            )

            card = SplitLeakageAddon().run({"manifest_path": str(manifest)})
            public = card.to_public_dict()

            self.assertEqual(public["status"], "needs_review")
            self.assertEqual(public["metrics"]["cross_split_duplicate_hash_count"], "suppressed")
            self.assertTrue(public["suppression_applied"])
            self.assertNotIn("h-shared", str(public))
            self.assertNotIn("/data/fundus", str(public))

    def test_metric_analysis_does_not_invent_missing_metrics(self) -> None:
        with TemporaryDirectory() as temp_dir:
            metrics_path = Path(temp_dir) / "metrics.json"
            metrics_path.write_text('{"auc": 0.731, "accuracy": 0.81}', encoding="utf-8")

            card = MetricAnalysisAddon().run({"metrics_path": str(metrics_path)})
            public = card.to_public_dict()

            self.assertEqual(public["metrics"]["auc"], 0.731)
            self.assertEqual(public["metrics"]["accuracy"], 0.81)
            self.assertNotIn("sensitivity", public["metrics"])
            self.assertIn("missing metric: sensitivity", public["caveats"])

    def test_metric_analysis_uses_inherited_public_analysis_scope(self) -> None:
        with TemporaryDirectory() as temp_dir:
            metrics_path = Path(temp_dir) / "metrics.json"
            metrics_path.write_text('{"auc": 0.731, "accuracy": 0.81}', encoding="utf-8")

            public = MetricAnalysisAddon().run(
                {
                    "metrics_path": str(metrics_path),
                    "metrics_id": "baseline-metrics",
                    "analysis_scope": "dataset:fundus-v1",
                }
            ).to_public_dict()

            self.assertEqual("dataset:fundus-v1", public["analysis_scope"])
            self.assertNotIn(str(metrics_path), str(public))

    def test_metric_analysis_keeps_only_finite_numeric_metric_values(self) -> None:
        with TemporaryDirectory() as temp_dir:
            metrics_path = Path(temp_dir) / "metrics.json"
            metrics_path.write_text(
                '{"auc": "not measured", "accuracy": NaN, "sensitivity": true, "specificity": 0.82}',
                encoding="utf-8",
            )

            public = MetricAnalysisAddon().run({"metrics_path": str(metrics_path)}).to_public_dict()

            self.assertEqual("needs_review", public["status"])
            self.assertEqual({"specificity": 0.82}, public["metrics"])
            self.assertIn("invalid metric value: auc", public["caveats"])
            self.assertIn("invalid metric value: accuracy", public["caveats"])
            self.assertIn("invalid metric value: sensitivity", public["caveats"])
            self.assertNotIn("not measured", str(public))
            self.assertNotIn("NaN", str(public))

    def test_subgroup_metrics_reports_public_metric_gaps(self) -> None:
        with TemporaryDirectory() as temp_dir:
            metrics_path = Path(temp_dir) / "metrics.json"
            metrics_path.write_text(
                '{"subgroups":[{"group":"camera_a","n":20,"auc":0.74,"accuracy":0.82},'
                '{"group":"camera_b","n":18,"auc":0.70,"accuracy":0.78}]}',
                encoding="utf-8",
            )

            public = SubgroupMetricAddon().run(
                {"metrics_path": str(metrics_path), "metrics_id": "baseline-metrics"}
            ).to_public_dict()

            self.assertEqual("ok", public["status"])
            self.assertEqual("subgroup_metric_analysis", public["analysis_type"])
            self.assertEqual("metrics:baseline-metrics", public["analysis_scope"])
            self.assertEqual(0.04, public["metrics"]["auc_max_gap"])
            self.assertIn({"subgroup": "camera_a", "n": 20, "auc": 0.74, "accuracy": 0.82}, public["tables"][0]["rows"])
            self.assertNotIn(str(metrics_path), str(public))

    def test_subgroup_metrics_suppresses_small_cells_without_group_names(self) -> None:
        with TemporaryDirectory() as temp_dir:
            metrics_path = Path(temp_dir) / "metrics.json"
            metrics_path.write_text(
                '{"subgroups":[{"group":"camera_a","n":20,"auc":0.74},'
                '{"group":"rare_bucket","n":3,"auc":0.51}]}',
                encoding="utf-8",
            )

            public = SubgroupMetricAddon().run({"metrics_path": str(metrics_path)}).to_public_dict()

            self.assertTrue(public["suppression_applied"])
            self.assertEqual({}, public["metrics"])
            self.assertEqual([{"subgroup": "suppressed", "n": "suppressed"}], public["tables"][0]["rows"])
            self.assertNotIn("rare_bucket", str(public))
            self.assertNotIn("3", str(public))

    def test_error_analysis_suppresses_small_cells_and_prevents_differencing(self) -> None:
        card = ErrorAnalysisAddon().run(
            {
                "false_positive_count": 8,
                "false_negative_count": 3,
                "suppress_below": 5,
            }
        )
        public = card.to_public_dict()

        self.assertTrue(public["suppression_applied"])
        self.assertNotIn("3", str(public))
        self.assertNotIn("11", str(public))
        self.assertNotIn("false_negative_count", public["metrics"])

    def test_error_analysis_does_not_allow_caller_to_lower_suppression_threshold(self) -> None:
        card = ErrorAnalysisAddon().run(
            {
                "false_positive_count": 8,
                "false_negative_count": 3,
                "suppress_below": 1,
            }
        )
        public = card.to_public_dict()

        self.assertTrue(public["suppression_applied"])
        self.assertEqual({}, public["metrics"])
        self.assertIn({"error_type": "suppressed", "n": "suppressed"}, public["tables"][0]["rows"])
        self.assertNotIn("3", str(public))
        self.assertNotIn("11", str(public))

    def test_class_balance_summarizes_public_retinamnist_without_rows(self) -> None:
        manifest = Path(__file__).resolve().parents[1] / "examples" / "public_retinamnist_manifest.csv"

        public = ClassBalanceAddon().run(
            {"manifest_path": str(manifest), "manifest_id": "retinamnist-public"}
        ).to_public_dict()

        self.assertEqual("class_balance", public["analysis_type"])
        self.assertEqual("dataset:retinamnist-public", public["analysis_scope"])
        self.assertEqual(75, public["metrics"]["n_rows"])
        self.assertEqual(5, public["metrics"]["n_labels"])
        self.assertEqual(7.8, public["metrics"]["class_imbalance_ratio"])
        self.assertIn({"label": "0", "n": 39}, public["tables"][0]["rows"])
        self.assertNotIn("retinamnist-train-000000", str(public))
        self.assertNotIn("medmnist://", str(public))
        self.assertNotIn(str(manifest), str(public))

    def test_class_balance_suppresses_small_label_cells(self) -> None:
        with TemporaryDirectory() as temp_dir:
            manifest = Path(temp_dir) / "manifest.csv"
            manifest.write_text(
                "patient_id,image_path,image_hash,split,label\n"
                "P12345,/data/fundus/a.png,h1,train,0\n"
                "P99999,/data/fundus/b.png,h2,val,1\n",
                encoding="utf-8",
            )

            public = ClassBalanceAddon().run({"manifest_path": str(manifest)}).to_public_dict()

            self.assertTrue(public["suppression_applied"])
            self.assertEqual("suppressed", public["metrics"]["n_rows"])
            self.assertEqual("suppressed", public["metrics"]["n_labels"])
            self.assertNotIn("class_imbalance_ratio", public["metrics"])
            self.assertEqual([{"label": "suppressed", "n": "suppressed"}], public["tables"][0]["rows"])
            self.assertNotIn("P12345", str(public))
            self.assertNotIn("/data/fundus", str(public))

    def test_model_card_summary_uses_aggregate_dataset_and_metrics(self) -> None:
        with TemporaryDirectory() as temp_dir:
            metrics_path = Path(temp_dir) / "metrics.json"
            metrics_path.write_text(
                '{"auc": 0.731, "accuracy": 0.81, "sensitivity": 0.76, "specificity": 0.84}',
                encoding="utf-8",
            )
            manifest = Path(__file__).resolve().parents[1] / "examples" / "public_retinamnist_manifest.csv"

            public = ModelCardSummaryAddon().run(
                {
                    "manifest_path": str(manifest),
                    "metrics_path": str(metrics_path),
                    "manifest_id": "retinamnist-public",
                    "metrics_id": "baseline-metrics",
                }
            ).to_public_dict()

        self.assertEqual("model_card_summary", public["analysis_type"])
        self.assertEqual("dataset:retinamnist-public", public["analysis_scope"])
        self.assertEqual(75, public["metrics"]["n_rows"])
        self.assertEqual("suppressed", public["metrics"]["n_splits"])
        self.assertEqual(5, public["metrics"]["n_labels"])
        self.assertEqual(0.731, public["metrics"]["auc"])
        self.assertIn("not clinical validation", " ".join(public["caveats"]))
        self.assertNotIn("metrics_path", str(public))
        self.assertNotIn("manifest_path", str(public))
        self.assertNotIn("medmnist://", str(public))

    def test_report_finalizer_uses_latest_card_when_card_id_is_reused(self) -> None:
        report = ReportFinalizerAddon().run(
            {
                "title": "Fundus data report",
                "cards": [
                    {
                        "card_id": "dataset-preflight",
                        "title": "Dataset preflight",
                        "analysis_type": "dataset_preflight",
                        "status": "ok",
                        "summary": "Older aggregate result.",
                        "metrics": {"n_rows": 10},
                        "tables": [],
                        "caveats": [],
                        "suppression_applied": False,
                    },
                    {
                        "card_id": "dataset-preflight",
                        "title": "Dataset preflight",
                        "analysis_type": "dataset_preflight",
                        "status": "ok",
                        "summary": "Latest aggregate result is ready for report.",
                        "metrics": {"n_rows": 12},
                        "tables": [],
                        "caveats": ["Latest card supersedes the prior release."],
                        "suppression_applied": False,
                    },
                ],
            }
        )
        public = report.to_public_dict()

        self.assertEqual(["dataset-preflight"], public["source_card_ids"])
        self.assertEqual(1, len(public["sections"]))
        self.assertEqual("ok", public["sections"][0]["status"])
        self.assertEqual("Latest aggregate result is ready for report.", public["sections"][0]["summary"])
        self.assertEqual(12, public["sections"][0]["metrics"]["n_rows"])
        self.assertNotIn("Older aggregate result.", str(public))

    def test_report_finalizer_rejects_non_ok_analysis_cards(self) -> None:
        for status in ("needs_review", "blocked", "failed"):
            with self.subTest(status=status):
                with self.assertRaisesRegex(ValueError, "report_evidence_not_ready"):
                    ReportFinalizerAddon().run(
                        {
                            "title": "Premature report",
                            "cards": [
                                {
                                    "card_id": "dataset-preflight",
                                    "title": "Dataset preflight",
                                    "analysis_type": "dataset_preflight",
                                    "status": status,
                                    "summary": "Aggregate data is not ready to close the goal.",
                                    "metrics": {"n_rows": 10},
                                    "tables": [],
                                    "caveats": ["Operator must resolve this before final report."],
                                    "suppression_applied": False,
                                }
                            ],
                        }
                    )

    def test_report_finalizer_allows_acknowledged_needs_review_preflight(self) -> None:
        report = ReportFinalizerAddon().run(
            {
                "title": "Acknowledged preflight report",
                "cards": [
                    {
                        "source_event_id": "goal-abc123def456-event-000004",
                        "card_id": "dataset-preflight",
                        "title": "Dataset preflight",
                        "analysis_type": "dataset_preflight",
                        "status": "needs_review",
                        "summary": "Aggregate duplicate-hash caveat was reviewed by the operator.",
                        "metrics": {"n_rows": 10, "cross_split_duplicate_hash_count": "suppressed"},
                        "tables": [],
                        "caveats": ["Operator acknowledged the aggregate review caveat."],
                        "suppression_applied": True,
                    }
                ],
                "events": [
                    {
                        "event_id": "goal-abc123def456-event-000005",
                        "event_type": "data_preflight_review_acknowledged",
                        "public_payload": {
                            "preflight_event_id": "goal-abc123def456-event-000004",
                            "preflight_status": "needs_review",
                            "reason": "operator reviewed aggregate duplicate-hash caveat",
                        },
                    }
                ],
            }
        )
        public = report.to_public_dict()

        self.assertEqual("ok", public["status"])
        self.assertEqual(["dataset-preflight"], public["source_card_ids"])
        self.assertTrue(any(section.get("section_type") == "data_preflight_review_acknowledged" for section in public["sections"]))
        self.assertIn("operator reviewed aggregate duplicate-hash caveat", str(public))
        self.assertNotIn("patient_id", str(public))
        self.assertNotIn("/data/", str(public))

    def test_report_finalizer_omits_stale_preflight_acknowledgement_for_superseded_card(self) -> None:
        report = ReportFinalizerAddon().run(
            {
                "title": "Latest preflight report",
                "cards": [
                    {
                        "source_event_id": "goal-abc123def456-event-000004",
                        "card_id": "dataset-preflight",
                        "title": "Dataset preflight",
                        "analysis_type": "dataset_preflight",
                        "status": "needs_review",
                        "summary": "Older duplicate-hash caveat was reviewed.",
                        "metrics": {"n_rows": 10, "cross_split_duplicate_hash_count": "suppressed"},
                        "tables": [],
                        "caveats": ["Older card was superseded."],
                        "suppression_applied": True,
                    },
                    {
                        "source_event_id": "goal-abc123def456-event-000006",
                        "card_id": "dataset-preflight",
                        "title": "Dataset preflight",
                        "analysis_type": "dataset_preflight",
                        "status": "ok",
                        "summary": "Latest aggregate preflight passed.",
                        "metrics": {"n_rows": 12},
                        "tables": [],
                        "caveats": [],
                        "suppression_applied": False,
                    },
                ],
                "events": [
                    {
                        "event_id": "goal-abc123def456-event-000005",
                        "event_type": "data_preflight_review_acknowledged",
                        "public_payload": {
                            "preflight_event_id": "goal-abc123def456-event-000004",
                            "preflight_status": "needs_review",
                            "reason": "operator reviewed superseded duplicate-hash caveat",
                        },
                    }
                ],
            }
        )
        public = report.to_public_dict()

        self.assertEqual(["dataset-preflight"], public["source_card_ids"])
        self.assertEqual("Latest aggregate preflight passed.", public["sections"][0]["summary"])
        self.assertFalse(any(section.get("section_type") == "data_preflight_review_acknowledged" for section in public["sections"]))
        self.assertNotIn("superseded duplicate-hash caveat", str(public))

    def test_report_finalizer_omits_llm_event_grounded_in_superseded_card(self) -> None:
        report = ReportFinalizerAddon().run(
            {
                "title": "Latest preflight report",
                "cards": [
                    {
                        "source_event_id": "goal-abc123def456-event-000004",
                        "card_id": "dataset-preflight",
                        "title": "Dataset preflight",
                        "analysis_type": "dataset_preflight",
                        "status": "ok",
                        "summary": "Older aggregate preflight.",
                        "metrics": {"n_rows": 10},
                        "tables": [],
                        "caveats": [],
                        "suppression_applied": False,
                    },
                    {
                        "source_event_id": "goal-abc123def456-event-000009",
                        "card_id": "dataset-preflight",
                        "title": "Dataset preflight",
                        "analysis_type": "dataset_preflight",
                        "status": "ok",
                        "summary": "Latest aggregate preflight.",
                        "metrics": {"n_rows": 12},
                        "tables": [],
                        "caveats": [],
                        "suppression_applied": False,
                    },
                ],
                "events": [
                    {
                        "event_id": "goal-abc123def456-event-000007",
                        "event_type": "llm_public_event",
                        "public_payload": {
                            "command": "propose_hypothesis",
                            "public_event": {"text": "Old hypothesis grounded in superseded preflight."},
                            "evidence_refs": [
                                {
                                    "id": "dataset-preflight",
                                    "type": "DataAnalysisCard",
                                    "summary": "Older aggregate preflight.",
                                    "source_event_id": "goal-abc123def456-event-000004",
                                }
                            ],
                        },
                    }
                ],
            }
        )
        public = report.to_public_dict()

        self.assertEqual(["dataset-preflight"], public["source_card_ids"])
        self.assertEqual("Latest aggregate preflight.", public["sections"][0]["summary"])
        self.assertFalse(any(section.get("section_type") == "llm_public_event" for section in public["sections"]))
        self.assertNotIn("Old hypothesis grounded in superseded preflight.", str(public))

    def test_report_finalizer_rejects_mixed_analysis_scopes(self) -> None:
        with self.assertRaisesRegex(ValueError, "report_scope_mismatch"):
            ReportFinalizerAddon().run(
                {
                    "title": "Mixed scope report",
                    "cards": [
                        {
                            "analysis_scope": "dataset:fundus-v1",
                            "card_id": "dataset-preflight",
                            "title": "Dataset preflight",
                            "analysis_type": "dataset_preflight",
                            "status": "ok",
                            "summary": "Preflight from fundus-v1.",
                            "metrics": {"n_rows": 10},
                            "tables": [],
                            "caveats": [],
                            "suppression_applied": False,
                        },
                        {
                            "analysis_scope": "dataset:fundus-v2",
                            "card_id": "metric-analysis",
                            "title": "Metric analysis",
                            "analysis_type": "metric_analysis",
                            "status": "ok",
                            "summary": "Metrics from a different dataset scope.",
                            "metrics": {"auc": 0.731},
                            "tables": [],
                            "caveats": [],
                            "suppression_applied": False,
                        },
                    ],
                }
            )

    def test_report_finalizer_rejects_cross_card_small_cell_reconstruction(self) -> None:
        with self.assertRaises(PublicReleaseError):
            ReportFinalizerAddon().run(
                {
                    "title": "Bad complement report",
                    "cards": [
                        {
                            "card_id": "dataset-total",
                            "title": "Dataset total",
                            "analysis_type": "inventory",
                            "status": "ok",
                            "summary": "Dataset total count passed public threshold.",
                            "metrics": {"n_rows": 10},
                            "tables": [],
                            "caveats": [],
                            "suppression_applied": False,
                        },
                        {
                            "card_id": "split-visible-plus-hidden",
                            "title": "Split counts",
                            "analysis_type": "inventory",
                            "status": "ok",
                            "summary": "One split was suppressed.",
                            "metrics": {},
                            "tables": [
                                {
                                    "name": "split_counts",
                                    "rows": [
                                        {"split": "train", "n": 7},
                                        {"split": "suppressed", "n": "suppressed"},
                                    ],
                                }
                            ],
                            "caveats": ["Small cells are suppressed before release."],
                            "suppression_applied": True,
                        },
                    ],
                }
            )


if __name__ == "__main__":
    unittest.main()
