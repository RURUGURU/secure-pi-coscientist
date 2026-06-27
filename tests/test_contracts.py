from __future__ import annotations

import unittest

from pi_agent.contracts.cards import DataAnalysisCard, PublicArtifactRef, PublicEventEnvelope, PublicReportCard
from pi_agent.contracts.release import PublicReleaseError, validate_public_payload


class PublicReleaseContractTests(unittest.TestCase):
    def test_valid_aggregate_card_serializes(self) -> None:
        card = DataAnalysisCard(
            card_id="card-data-inventory",
            title="Dataset inventory",
            analysis_type="inventory",
            status="ok",
            summary="100 synthetic rows across train and validation splits.",
            metrics={"n_rows": 100, "n_train": 80, "n_val": 20},
            tables=[{"name": "split_counts", "rows": [{"split": "train", "n": 80}, {"split": "val", "n": 20}]}],
            caveats=[],
            suppression_applied=False,
        )

        public = card.to_public_dict()

        self.assertEqual(public["card_id"], "card-data-inventory")
        self.assertNotIn("/data/", str(public))
        self.assertNotIn("patient_id", str(public))

    def test_nested_patient_identifier_is_rejected(self) -> None:
        card = DataAnalysisCard(
            card_id="card-bad",
            title="Bad card",
            analysis_type="inventory",
            status="ok",
            summary="Looks aggregate but leaks nested rows.",
            tables=[{"name": "rows", "rows": [{"patient_id": "P12345", "split": "val"}]}],
        )

        with self.assertRaises(PublicReleaseError):
            card.to_public_dict()

    def test_generic_patient_identifier_phrase_is_allowed(self) -> None:
        validate_public_payload(
            {
                "summary": (
                    "Aggregate synthetic evidence can describe privacy controls "
                    "without exposing patient identifiers."
                )
            }
        )

    def test_small_count_metric_must_be_suppressed(self) -> None:
        card = DataAnalysisCard(
            card_id="card-small",
            title="Small cohort inventory",
            analysis_type="inventory",
            status="ok",
            summary="Synthetic aggregate dataset checks passed.",
            metrics={"n_rows": 2},
            tables=[{"name": "split_counts", "rows": [{"split": "suppressed", "n": "suppressed"}]}],
            caveats=["Small cells are suppressed before release."],
            suppression_applied=True,
        )

        with self.assertRaises(PublicReleaseError):
            card.to_public_dict()

    def test_suppressed_small_count_metric_serializes(self) -> None:
        card = DataAnalysisCard(
            card_id="card-small",
            title="Small cohort inventory",
            analysis_type="inventory",
            status="ok",
            summary="Synthetic aggregate dataset checks passed with small cells suppressed.",
            metrics={"n_rows": "suppressed"},
            tables=[{"name": "split_counts", "rows": [{"split": "suppressed", "n": "suppressed"}]}],
            caveats=["Small cells are suppressed before release."],
            suppression_applied=True,
        )

        public = card.to_public_dict()

        self.assertEqual("suppressed", public["metrics"]["n_rows"])

    def test_unix_raw_image_path_is_rejected(self) -> None:
        with self.assertRaises(PublicReleaseError):
            validate_public_payload({"summary": "Inspect /data/fundus/P12345.png"})

    def test_windows_raw_image_path_is_rejected(self) -> None:
        with self.assertRaises(PublicReleaseError):
            validate_public_payload({"summary": r"Inspect C:\data\fundus\P12345.png"})

    def test_public_payload_rejects_urls_and_bearer_tokens(self) -> None:
        with self.assertRaises(PublicReleaseError):
            validate_public_payload({"summary": "Worker is at http://192.168.56.20:9000"})
        with self.assertRaises(PublicReleaseError):
            validate_public_payload({"summary": "Authorization: Bearer secret-token"})

    def test_public_payload_rejects_secret_like_keys(self) -> None:
        with self.assertRaises(PublicReleaseError):
            validate_public_payload({"worker_url": "redacted"})
        with self.assertRaises(PublicReleaseError):
            validate_public_payload({"api_token": "redacted"})

    def test_private_artifact_id_is_rejected(self) -> None:
        event = PublicEventEnvelope(
            event_id="goal-abc123def456-event-000001",
            goal_id="goal-abc123def456",
            seq=1,
            event_type="final_report_ready",
            public_payload={
                "worker_status": "ok",
                "command": "finalize_report",
                "public_output_type": "PublicReportCard",
                "public_report": {"report_id": "pub-report-abc123", "title": "Report", "status": "ok", "summary": "Ready."},
            },
            artifact_refs=[
                PublicArtifactRef(
                    artifact_id="private-artifact-123",
                    artifact_type="public_report",
                    display_name="report.html",
                )
            ],
        )

        with self.assertRaises(PublicReleaseError):
            event.to_public_dict()

    def test_relative_artifact_path_is_rejected(self) -> None:
        event = PublicEventEnvelope(
            event_id="goal-abc123def456-event-000001",
            goal_id="goal-abc123def456",
            seq=1,
            event_type="final_report_ready",
            public_payload={
                "worker_status": "ok",
                "command": "finalize_report",
                "public_output_type": "PublicReportCard",
                "public_report": {"relative_path": "../private/trace.jsonl"},
            },
            artifact_refs=[],
        )

        with self.assertRaises(PublicReleaseError):
            event.to_public_dict()

    def test_public_artifact_ref_serializes(self) -> None:
        event = PublicEventEnvelope(
            event_id="goal-abc123def456-event-000001",
            goal_id="goal-abc123def456",
            seq=1,
            event_type="final_report_ready",
            public_payload={
                "worker_status": "ok",
                "command": "finalize_report",
                "public_output_type": "PublicReportCard",
                "public_report": {"report_id": "pub-report-abc123", "title": "Report", "status": "ok", "summary": "Ready."},
            },
            artifact_refs=[
                PublicArtifactRef(
                    artifact_id="pub-report-abc123",
                    artifact_type="public_report",
                    display_name="report",
                )
            ],
        )

        public = event.to_public_dict()

        self.assertEqual(public["artifact_refs"][0]["artifact_id"], "pub-report-abc123")

    def test_public_event_envelope_rejects_unknown_event_type(self) -> None:
        event = PublicEventEnvelope(
            event_id="goal-abc123def456-event-000001",
            goal_id="goal-abc123def456",
            seq=1,
            event_type="data_analysis_card",
            public_payload={"summary": "old ad-hoc event type"},
        )

        with self.assertRaises(PublicReleaseError):
            event.to_public_dict()

    def test_public_event_envelope_requires_stable_id_and_payload_shape(self) -> None:
        bad_id = PublicEventEnvelope(
            event_id="event-000001",
            goal_id="goal-abc123def456",
            seq=1,
            event_type="goal_created",
            public_payload={"title": "Goal", "objective": "Run one public step."},
        )
        missing_payload_key = PublicEventEnvelope(
            event_id="goal-abc123def456-event-000001",
            goal_id="goal-abc123def456",
            seq=1,
            event_type="goal_created",
            public_payload={"title": "Goal"},
        )
        extra_payload_key = PublicEventEnvelope(
            event_id="goal-abc123def456-event-000001",
            goal_id="goal-abc123def456",
            seq=1,
            event_type="goal_created",
            public_payload={"title": "Goal", "objective": "Run one public step.", "unexpected": "redacted"},
        )

        with self.assertRaises(PublicReleaseError):
            bad_id.to_public_dict()
        with self.assertRaises(PublicReleaseError):
            missing_payload_key.to_public_dict()
        with self.assertRaises(PublicReleaseError):
            extra_payload_key.to_public_dict()

    def test_public_report_card_serializes_validated_sections_and_charts(self) -> None:
        report = PublicReportCard(
            report_id="pub-report-abc123",
            title="Fundus aggregate report",
            status="ok",
            summary="Final public report from 1 validated analysis card.",
            sections=[
                {
                    "card_id": "dataset-preflight",
                    "title": "Dataset preflight",
                    "status": "ok",
                    "summary": "Synthetic aggregate dataset checks passed.",
                }
            ],
            source_card_ids=["dataset-preflight"],
            charts=[
                {
                    "chart_id": "dataset-preflight-split_counts",
                    "title": "split counts",
                    "source_card_id": "dataset-preflight",
                    "table_name": "split_counts",
                    "rows": [{"split": "suppressed", "n": "suppressed"}],
                }
            ],
            caveats=["Small cells are suppressed before release."],
        )

        public = report.to_public_dict()

        self.assertEqual("pub-report-abc123", public["report_id"])
        self.assertEqual(["dataset-preflight"], public["source_card_ids"])
        self.assertEqual("split_counts", public["charts"][0]["table_name"])
        self.assertNotIn("/data/", str(public))
        self.assertNotIn("patient_id", str(public))

    def test_public_report_card_rejects_sensitive_section_content(self) -> None:
        report = PublicReportCard(
            report_id="pub-report-bad",
            title="Bad report",
            status="ok",
            summary="Final public report from 1 validated analysis card.",
            sections=[
                {
                    "card_id": "bad-card",
                    "title": "Bad section",
                    "status": "ok",
                    "summary": "patient_id: P12345 at /data/fundus/a.png",
                }
            ],
            source_card_ids=["bad-card"],
        )

        with self.assertRaises(PublicReleaseError):
            report.to_public_dict()

    def test_public_report_card_rejects_small_count_section_metric(self) -> None:
        report = PublicReportCard(
            report_id="pub-report-bad",
            title="Bad report",
            status="ok",
            summary="Final public report from 1 validated analysis card.",
            sections=[
                {
                    "card_id": "bad-small-card",
                    "title": "Invalid section",
                    "analysis_type": "dataset_preflight",
                    "status": "ok",
                    "summary": "Small cell is exposed in a report section.",
                    "metrics": {"n_rows": 2},
                    "caveats": [],
                    "suppression_applied": False,
                }
            ],
            source_card_ids=["bad-small-card"],
        )

        with self.assertRaises(PublicReleaseError):
            report.to_public_dict()

    def test_public_report_card_rejects_cross_card_small_cell_reconstruction(self) -> None:
        report = PublicReportCard(
            report_id="pub-report-bad",
            title="Bad report",
            status="ok",
            summary="Final public report from 2 validated analysis cards.",
            sections=[
                {
                    "card_id": "dataset-total",
                    "title": "Dataset total",
                    "analysis_type": "inventory",
                    "status": "ok",
                    "summary": "Dataset total count passed public threshold.",
                    "metrics": {"n_rows": 10},
                    "caveats": [],
                    "suppression_applied": False,
                }
            ],
            source_card_ids=["dataset-total", "split-visible-plus-hidden"],
            charts=[
                {
                    "chart_id": "split-visible-plus-hidden-split_counts",
                    "title": "split counts",
                    "source_card_id": "split-visible-plus-hidden",
                    "table_name": "split_counts",
                    "rows": [
                        {"split": "train", "n": 7},
                        {"split": "suppressed", "n": "suppressed"},
                    ],
                }
            ],
        )

        with self.assertRaises(PublicReleaseError):
            report.to_public_dict()


class PublicReleaseHardeningTests(unittest.TestCase):
    """Regression tests for the post-review release/Sentinel hardening."""

    def test_bytes_leaf_is_rejected(self) -> None:
        with self.assertRaises(PublicReleaseError):
            validate_public_payload({"thumbnail": b"\x89PNG raw bytes"})

    def test_additional_path_roots_are_rejected(self) -> None:
        for value in (
            "/var/data/phi.csv",
            "/tmp/patient_export.json",
            "/etc/secrets",
            "/opt/private/study",
            "/srv/data/img.dcm",
            "C:/Users/jun/phi",
            "file:///etc/shadow",
        ):
            with self.subTest(value=value):
                with self.assertRaises(PublicReleaseError):
                    validate_public_payload({"note": f"see {value}"})

    def test_additional_sensitive_keys_are_rejected(self) -> None:
        for key in ("dob", "date_of_birth", "ssn", "password", "client_secret", "study_uid", "email", "phone_number"):
            with self.subTest(key=key):
                with self.assertRaises(PublicReleaseError):
                    validate_public_payload({key: "x"})

    def test_safe_aggregate_values_still_pass(self) -> None:
        # No false positives on legitimate public payloads.
        validate_public_payload(
            {
                "split": "train",
                "label": "0",
                "metrics": {"n_rows": 50, "auc": 0.73},
                "analysis_scope": "dataset:synthetic-demo",
                "endpoint_kind": "loopback",
                "summary": "50 manifest rows summarized without row-level records.",
            }
        )

    def test_sentinel_redacts_full_path_not_just_prefix(self) -> None:
        from pi_agent.security.sentinel import inspect_message

        result = inspect_message("raw at /var/data/patients/study_notes.csv")
        self.assertFalse(result.is_allowed)
        self.assertNotIn("study_notes", result.redacted_content)
        self.assertNotIn("/var/data", result.redacted_content)

    def test_count_table_buckets_non_allowlisted_label_values(self) -> None:
        from pi_agent.addons.data_common import REDACTED_TABLE_KEY, safe_count_table

        rows, _ = safe_count_table({"Smith^John": 9, "metastatic note": 7, "0": 11}, "label")
        keys = {row["label"] for row in rows}
        self.assertIn(REDACTED_TABLE_KEY, keys)
        self.assertIn("0", keys)
        self.assertNotIn("Smith^John", keys)
        self.assertNotIn("metastatic note", keys)


if __name__ == "__main__":
    unittest.main()
