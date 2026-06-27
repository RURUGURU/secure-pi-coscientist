from __future__ import annotations

import unittest

from pi_agent.contracts.cards import validate_public_release
from pi_agent.contracts.release import (
    PublicReleaseError,
    SENSITIVE_TEXT_PATTERNS,
    validate_public_payload,
)


class DictKeyScanTests(unittest.TestCase):
    """Dict KEYS must be scanned with the same text detectors as values."""

    def test_absolute_path_in_dict_key_is_rejected(self) -> None:
        with self.assertRaises(PublicReleaseError):
            validate_public_release({"/data/fundus/P12345.png": 1})

    def test_windows_path_in_dict_key_is_rejected(self) -> None:
        with self.assertRaises(PublicReleaseError):
            validate_public_release({r"C:\data\phi.csv": 1})

    def test_patient_code_in_dict_key_is_rejected(self) -> None:
        with self.assertRaises(PublicReleaseError):
            validate_public_release({"P123": 7})

    def test_http_url_in_dict_key_is_rejected(self) -> None:
        with self.assertRaises(PublicReleaseError):
            validate_public_release({"http://192.168.56.20:9000": "worker"})

    def test_nested_path_dict_key_is_rejected(self) -> None:
        with self.assertRaises(PublicReleaseError):
            validate_public_release({"metrics": {"/etc/secrets": 9}})


class StructuredPhiDetectorTests(unittest.TestCase):
    """Low-false-positive PHI backstops in free-text VALUES."""

    def test_ssn_in_text_value_is_rejected(self) -> None:
        with self.assertRaises(PublicReleaseError):
            validate_public_release({"summary": "subject SSN 123-45-6789 on file"})

    def test_phone_in_text_value_is_rejected(self) -> None:
        with self.assertRaises(PublicReleaseError):
            validate_public_release({"summary": "call 555-123-4567 for results"})

    def test_email_in_text_value_is_rejected(self) -> None:
        with self.assertRaises(PublicReleaseError):
            validate_public_release({"summary": "contact jane.doe@hospital.org"})

    def test_dicom_uid_in_text_value_is_rejected(self) -> None:
        with self.assertRaises(PublicReleaseError):
            validate_public_release(
                {"summary": "series 1.2.840.113619.2.55.3.604688 archived"}
            )

    def test_phi_detectors_are_registered(self) -> None:
        names = {name for name, _ in SENSITIVE_TEXT_PATTERNS}
        self.assertIn("us_ssn", names)
        self.assertIn("us_phone", names)
        self.assertIn("email_like", names)
        self.assertIn("dicom_uid_like", names)

    def test_sentinel_mirrors_phi_detectors(self) -> None:
        from pi_agent.security.sentinel import BLOCK_PATTERNS, inspect_message

        names = {name for name, _ in BLOCK_PATTERNS}
        self.assertIn("us_ssn", names)
        self.assertIn("us_phone", names)
        self.assertIn("email_like", names)
        self.assertIn("dicom_uid_like", names)

        result = inspect_message("subject SSN 123-45-6789 contact jane.doe@hospital.org")
        self.assertFalse(result.is_allowed)
        self.assertNotIn("123-45-6789", result.redacted_content)
        self.assertNotIn("jane.doe@hospital.org", result.redacted_content)


class FloatCountTests(unittest.TestCase):
    """Float counts must obey the same small-cell policy as ints."""

    def test_small_float_count_metric_is_rejected(self) -> None:
        with self.assertRaises(PublicReleaseError):
            validate_public_release({"metrics": {"n_rows": 3.0}})

    def test_small_float_row_count_is_rejected(self) -> None:
        with self.assertRaises(PublicReleaseError):
            validate_public_release(
                {"rows": [{"split": "train", "n": 2.0}]}
            )

    def test_nan_count_metric_is_rejected(self) -> None:
        with self.assertRaises(PublicReleaseError):
            validate_public_release({"metrics": {"n_rows": float("nan")}})

    def test_inf_count_metric_is_rejected(self) -> None:
        with self.assertRaises(PublicReleaseError):
            validate_public_release({"metrics": {"n_rows": float("inf")}})

    def test_negative_float_count_is_rejected(self) -> None:
        with self.assertRaises(PublicReleaseError):
            validate_public_release({"metrics": {"n_rows": -1.0}})

    def test_large_integral_float_count_is_allowed(self) -> None:
        validate_public_release({"metrics": {"n_rows": 50.0}})

    def test_safe_count_metric_suppresses_small_floats(self) -> None:
        from pi_agent.addons.data_common import safe_count_metric

        self.assertEqual("suppressed", safe_count_metric(3.0))
        self.assertEqual("suppressed", safe_count_metric(float("nan")))
        self.assertEqual(50.0, safe_count_metric(50.0))


class TableRowWhitelistTests(unittest.TestCase):
    """Positive schema for public count-table rows."""

    def test_free_text_column_in_row_is_rejected(self) -> None:
        with self.assertRaises(PublicReleaseError):
            validate_public_release(
                {"rows": [{"split": "train", "n": 9, "note": "metastatic finding"}]}
            )

    def test_unexpected_column_in_nested_table_is_rejected(self) -> None:
        with self.assertRaises(PublicReleaseError):
            validate_public_release(
                {
                    "tables": [
                        {
                            "name": "t",
                            "rows": [{"split": "train", "n": 9, "case_id": "abc"}],
                        }
                    ]
                }
            )

    def test_non_public_categorical_value_is_rejected(self) -> None:
        with self.assertRaises(PublicReleaseError):
            validate_public_release(
                {"rows": [{"label": "Smith^John", "n": 9}]}
            )

    def test_non_numeric_metric_column_is_rejected(self) -> None:
        with self.assertRaises(PublicReleaseError):
            validate_public_release(
                {"rows": [{"subgroup": "camera_a", "n": 20, "auc": "high"}]}
            )

    def test_row_without_count_is_rejected(self) -> None:
        with self.assertRaises(PublicReleaseError):
            validate_public_release(
                {"rows": [{"split": "train", "auc": 0.7}]}
            )


class LegitimateAggregatePayloadTests(unittest.TestCase):
    """No false positives on legitimate aggregate public payloads."""

    def test_aggregate_card_like_payload_passes(self) -> None:
        validate_public_release(
            {
                "card_id": "card-data-inventory",
                "report_id": "pub-report-abc123",
                "analysis_scope": "dataset:synthetic-demo",
                "suppression_applied": False,
                "source_event_id": "goal-abc-event-1",
                "missing_label": 0,
                "metrics": {
                    "n_total": 123456,
                    "n_cases": 80,
                    "accuracy": 0.81,
                    "auc": 0.73,
                    "auc_max_gap": 0.04,
                    "sensitivity": 0.76,
                    "specificity": 0.84,
                },
                "tables": [
                    {
                        "name": "subgroup_metrics",
                        "rows": [
                            {"subgroup": "camera_a", "n": 20, "auc": 0.74, "accuracy": 0.82},
                            {"subgroup": "camera_b", "n": 18, "auc": 0.70, "accuracy": 0.78},
                        ],
                    },
                    {
                        "name": "split_counts",
                        "rows": [
                            {"split": "train", "n": 80},
                            {"split": "val", "n": 20},
                        ],
                    },
                ],
                "summary": "123456 manifest rows summarized without row-level records.",
                "generated_at": "2026-06-27T12:00:00Z",
            }
        )

    def test_legitimate_metric_keys_pass(self) -> None:
        for key in (
            "n_total",
            "n_cases",
            "accuracy",
            "auc",
            "auc_max_gap",
            "card_id",
            "report_id",
            "analysis_scope",
            "suppression_applied",
            "source_event_id",
            "missing_label",
            "sensitivity",
            "specificity",
        ):
            with self.subTest(key=key):
                validate_public_payload({key: "x"})

    def test_suppressed_rows_pass(self) -> None:
        validate_public_release(
            {
                "tables": [
                    {
                        "name": "split_counts",
                        "rows": [{"split": "suppressed", "n": "suppressed"}],
                    }
                ]
            }
        )


if __name__ == "__main__":
    unittest.main()
