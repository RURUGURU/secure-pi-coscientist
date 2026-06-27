"""Regression tests for the second security-hardening pass.

Each test pins a fix for a vulnerability found in the deep audit:
- ReDoS / oversized public text in the release scanner.
- Fail-closed count and container validation in the public card schema.
- Request body-size / Content-Length guards on both HTTP servers.
"""

from __future__ import annotations

import time
import unittest

from pi_agent.contracts.cards import (
    DataAnalysisCard,
    validate_public_data_analysis_card_payload,
    validate_public_report_card_payload,
)
from pi_agent.contracts.release import (
    MAX_PUBLIC_TEXT_LEN,
    PublicReleaseError,
    validate_public_payload,
)
from pi_agent.web.server import validated_content_length as web_content_length
from pi_agent.worker.server import validated_content_length as worker_content_length


class ReleaseScannerDosTests(unittest.TestCase):
    def test_image_filename_regex_is_not_quadratic(self) -> None:
        # Previously O(N^2): a 40KB dash string took ~4s. Must now be sub-second.
        payload = {"summary": ("abc-" * 5_000) + ".xyz"}
        start = time.perf_counter()
        try:
            validate_public_payload(payload)
        except PublicReleaseError:
            pass
        self.assertLess(time.perf_counter() - start, 1.0)

    def test_oversized_public_text_is_blocked(self) -> None:
        with self.assertRaises(PublicReleaseError):
            validate_public_payload({"summary": "a" * (MAX_PUBLIC_TEXT_LEN + 1)})

    def test_text_at_limit_is_allowed(self) -> None:
        # A benign string exactly at the cap must still pass.
        validate_public_payload({"summary": "a" * MAX_PUBLIC_TEXT_LEN})


class CountValidationFailClosedTests(unittest.TestCase):
    def test_non_integer_count_values_are_blocked(self) -> None:
        for bad in (4.0, "4", None, [3], {"n": 3}):
            with self.subTest(value=bad):
                with self.assertRaises(PublicReleaseError):
                    validate_public_data_analysis_card_payload({"metrics": {"n_x": bad}})

    def test_suppressed_and_valid_int_counts_pass(self) -> None:
        validate_public_data_analysis_card_payload(
            {"metrics": {"n_rows": 100, "n_small": "suppressed", "missing_label": 0}}
        )

    def test_small_positive_count_still_blocked(self) -> None:
        with self.assertRaises(PublicReleaseError):
            validate_public_data_analysis_card_payload({"metrics": {"n_rows": 3}})


class ContainerTypeFailClosedTests(unittest.TestCase):
    def test_wrong_metrics_container_is_blocked(self) -> None:
        with self.assertRaises(PublicReleaseError):
            validate_public_data_analysis_card_payload({"metrics": [{"n_rows": 3}]})

    def test_wrong_tables_container_is_blocked(self) -> None:
        with self.assertRaises(PublicReleaseError):
            validate_public_data_analysis_card_payload({"tables": {"t": [{"n": 3}]}})

    def test_wrong_rows_container_is_blocked(self) -> None:
        with self.assertRaises(PublicReleaseError):
            validate_public_data_analysis_card_payload({"tables": [{"rows": {"r": 1}}]})

    def test_wrong_sections_container_is_blocked(self) -> None:
        with self.assertRaises(PublicReleaseError):
            validate_public_report_card_payload(
                {
                    "report_id": "r1",
                    "title": "t",
                    "status": "ok",
                    "summary": "s",
                    "sections": {"bad": 1},
                }
            )

    def test_legit_card_still_serializes(self) -> None:
        card = DataAnalysisCard(
            card_id="c1",
            title="ok",
            analysis_type="preflight",
            status="ok",
            summary="fine",
            metrics={"n_rows": 100, "n_train": 80},
            tables=[{"name": "t", "rows": [{"split": "train", "n": 80}]}],
        )
        public = card.to_public_dict()
        self.assertEqual(100, public["metrics"]["n_rows"])


class ReleaseScannerEvasionTests(unittest.TestCase):
    def test_path_used_as_dict_key_is_blocked(self) -> None:
        with self.assertRaises(PublicReleaseError):
            validate_public_payload({"/home/patient/img.dcm": 5})

    def test_token_used_as_dict_key_is_blocked(self) -> None:
        with self.assertRaises(PublicReleaseError):
            validate_public_payload({"https://10.0.0.5:9000/x": "ok"})

    def test_zero_width_obfuscated_patient_id_is_blocked(self) -> None:
        # "patient_id:" + zero-width space + "P12345" renders as one identifier.
        sneaky = "patient_id:" + chr(0x200B) + "P12345"
        with self.assertRaises(PublicReleaseError):
            validate_public_payload({"note": sneaky})

    def test_fullwidth_path_is_normalized_and_blocked(self) -> None:
        # NFKC folds the fullwidth solidus (U+FF0F) back to "/" -> absolute path.
        fullwidth = chr(0xFF0F).join(["", "home", "patient", "scan"])
        with self.assertRaises(PublicReleaseError):
            validate_public_payload({"note": fullwidth})

    def test_benign_payload_still_passes(self) -> None:
        validate_public_payload(
            {"title": "Aggregate dataset checks", "summary": "All synthetic, no PHI.", "n_rows": 100}
        )

    def test_synthetic_subject_ids_are_blocked(self) -> None:
        for value in ("Subject-0042", "enrollee_4521", "specimen9921", "subject0001"):
            with self.subTest(value=value):
                with self.assertRaises(PublicReleaseError):
                    validate_public_payload({"note": value})

    def test_extended_absolute_paths_are_blocked(self) -> None:
        for value in ("see /opt/private/x.csv", "wrote /var/lib/secret", "/etc/passwd", "/workspace/data"):
            with self.subTest(value=value):
                with self.assertRaises(PublicReleaseError):
                    validate_public_payload({"summary": value})

    def test_ordinary_prose_with_years_is_not_a_false_positive(self) -> None:
        # Common-word + number combos and scopes must NOT trip the identifier rule.
        for value in (
            "In this case 100 samples were aggregated.",
            "Study 2024 Analysis",
            "dataset:study-2024",
            "case 1234 outcomes",
        ):
            with self.subTest(value=value):
                validate_public_payload({"summary": value})

    def test_non_ascii_key_is_blocked(self) -> None:
        # Cyrillic homoglyph in a key ("pаtient_id") must be rejected outright.
        with self.assertRaises(PublicReleaseError):
            validate_public_payload({"p" + chr(0x0430) + "tient_id": 5})

    def test_deeply_nested_payload_is_blocked_not_crashed(self) -> None:
        node = {"x": 1}
        for _ in range(200):
            node = {"y": node}
        with self.assertRaises(PublicReleaseError):
            validate_public_payload(node)


class ManifestParsingTests(unittest.TestCase):
    def test_duplicate_columns_are_rejected(self) -> None:
        import tempfile
        from pathlib import Path

        from pi_agent.addons.data_common import load_manifest

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "m.csv"
            path.write_text("patient_id,split,split\nP1,train,val\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                load_manifest(str(path))

    def test_bom_prefixed_header_is_stripped(self) -> None:
        import tempfile
        from pathlib import Path

        from pi_agent.addons.data_common import load_manifest

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "m.csv"
            path.write_text("patient_id,split\nP1,train\n", encoding="utf-8-sig")
            rows = load_manifest(str(path))
            self.assertEqual("P1", rows[0]["patient_id"])  # not "﻿patient_id"


class WorkerErrorCodeSanitizerTests(unittest.TestCase):
    def test_snake_case_code_passes_through(self) -> None:
        from pi_agent.remote.client import _safe_worker_error_code

        self.assertEqual("proposal_hash_mismatch", _safe_worker_error_code("proposal_hash_mismatch", "fallback"))

    def test_text_with_phi_or_paths_is_replaced(self) -> None:
        from pi_agent.remote.client import _safe_worker_error_code

        self.assertEqual("fallback", _safe_worker_error_code("/data/patient/P12345 not found", "fallback"))
        self.assertEqual("fallback", _safe_worker_error_code("Error: MRN 9988776", "fallback"))


class WorkerResultViewTests(unittest.TestCase):
    def test_unknown_fields_are_stripped_before_browser(self) -> None:
        from pi_agent.web.server import _public_worker_result_view

        view = _public_worker_result_view(
            {
                "status": "ok",
                "command": "analyze_data",
                "public_output_type": "DataAnalysisCard",
                "public_card": {"card_id": "c1"},
                "debug_manifest_path": "/data/fundus/private.csv",
                "raw_model_output": "patient_id: P12345",
            }
        )
        self.assertEqual(
            {"status", "command", "public_output_type", "public_card"}, set(view)
        )
        self.assertNotIn("debug_manifest_path", view)
        self.assertNotIn("raw_model_output", view)


class GoalStoreConcurrencyTests(unittest.TestCase):
    def test_concurrent_appends_get_unique_sequential_seqs(self) -> None:
        import tempfile
        import threading
        from pathlib import Path

        from pi_agent.goals.store import GoalStore

        with tempfile.TemporaryDirectory() as tmp:
            store = GoalStore(Path(tmp))
            goal = store.create_goal("Concurrency probe", "Stress the public event log.")
            count = 30
            errors: list[Exception] = []
            barrier = threading.Barrier(count)

            def worker() -> None:
                try:
                    barrier.wait()
                    store.append_public_event(goal.goal_id, "worker_step_failed", {"reason": "probe"})
                except Exception as exc:  # noqa: BLE001 - surfaced via assertion
                    errors.append(exc)

            threads = [threading.Thread(target=worker) for _ in range(count)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()

            self.assertEqual([], errors)
            events = store.read_events(goal.goal_id, cursor=0)
            seqs = [event["seq"] for event in events]
            self.assertEqual(count, len(events))
            self.assertEqual(count, len(set(seqs)))  # no duplicated/lost seqs
            self.assertEqual(list(range(1, count + 1)), sorted(seqs))


class ComplementSmallCellTests(unittest.TestCase):
    def test_complement_of_total_and_missing_is_blocked_when_small(self) -> None:
        # 100 rows, 98 missing label -> only 2 labeled rows (a small cell).
        with self.assertRaises(PublicReleaseError):
            validate_public_data_analysis_card_payload(
                {"metrics": {"n_rows": 100, "missing_label": 98}}
            )

    def test_large_complement_passes(self) -> None:
        validate_public_data_analysis_card_payload(
            {"metrics": {"n_rows": 100, "missing_label": 5}}
        )

    def test_complement_anchor_covers_non_n_rows_totals(self) -> None:
        with self.assertRaises(PublicReleaseError):
            validate_public_data_analysis_card_payload(
                {"metrics": {"n_total": 100, "missing_label": 98}}
            )

    def test_complement_is_checked_in_report_sections(self) -> None:
        with self.assertRaises(PublicReleaseError):
            validate_public_report_card_payload(
                {
                    "report_id": "r1",
                    "title": "t",
                    "status": "ok",
                    "summary": "s",
                    "sections": [{"title": "x", "metrics": {"n_rows": 100, "missing_label": 98}}],
                }
            )


class TableKeyAllowlistAndClampTests(unittest.TestCase):
    def test_non_allowlisted_labels_are_bucketed(self) -> None:
        # Public count-table keys are allowlisted; a formula-injection or
        # otherwise non-conforming label (leading "=", "-", spaces, "Smith^John")
        # is bucketed into REDACTED_TABLE_KEY rather than released verbatim.
        from pi_agent.addons.data_common import REDACTED_TABLE_KEY, safe_count_table

        rows, suppressed = safe_count_table({"=cmd|calc": 9, "train": 9}, "label")
        self.assertFalse(suppressed)
        labels = {row["label"] for row in rows}
        self.assertIn(REDACTED_TABLE_KEY, labels)
        self.assertIn("train", labels)
        self.assertNotIn("=cmd|calc", labels)

    def test_allowlisted_labels_pass_verbatim(self) -> None:
        from pi_agent.addons.data_common import safe_count_table

        rows, suppressed = safe_count_table({"train": 9, "val": 9}, "split")
        self.assertFalse(suppressed)
        self.assertEqual({"train", "val"}, {row["split"] for row in rows})

    def test_suppress_below_is_clamped(self) -> None:
        from pi_agent.addons.data_common import (
            MAX_SUPPRESS_BELOW,
            MIN_SUPPRESS_BELOW,
            clamp_suppress_below,
        )

        self.assertEqual(MAX_SUPPRESS_BELOW, clamp_suppress_below(2**31))
        self.assertEqual(MIN_SUPPRESS_BELOW, clamp_suppress_below(0))
        self.assertEqual(MIN_SUPPRESS_BELOW, clamp_suppress_below("not-a-number"))
        self.assertEqual(20, clamp_suppress_below(20))


class ContentLengthGuardTests(unittest.TestCase):
    def test_accepts_normal_length(self) -> None:
        for guard in (web_content_length, worker_content_length):
            self.assertEqual(123, guard("123"))
            self.assertEqual(0, guard(None))

    def test_rejects_negative_length(self) -> None:
        for guard in (web_content_length, worker_content_length):
            with self.assertRaises(ValueError):
                guard("-1")

    def test_rejects_non_numeric_length(self) -> None:
        for guard in (web_content_length, worker_content_length):
            with self.assertRaises(ValueError):
                guard("not-a-number")

    def test_rejects_oversized_length(self) -> None:
        for guard in (web_content_length, worker_content_length):
            with self.assertRaises(ValueError):
                guard(str(10_000_000))


if __name__ == "__main__":
    unittest.main()
