from __future__ import annotations

import tempfile
import unittest

from pi_agent.contracts.release import PublicReleaseError
from pi_agent.goals.store import GoalStore


def _card_event(metrics=None, tables=None, scope=""):
    return ("step_result_card", {
        "step_id": "s", "worker_status": "ok", "command": "class_balance",
        "public_output_type": "DataAnalysisCard",
        "public_card": {
            "card_id": "pub-x", "title": "t", "analysis_type": "class_balance", "status": "ok",
            "summary": "s", "analysis_scope": scope, "metrics": metrics or {}, "tables": tables or [],
        },
    })


def _report_event(section_metrics):
    return ("final_report_ready", {
        "worker_status": "ok", "command": "finalize_report", "public_output_type": "PublicReportCard",
        "public_report": {
            "report_id": "pub-r", "title": "r", "status": "ok", "summary": "s",
            "sections": [{"title": "t", "metrics": section_metrics}],
            "source_card_ids": [], "charts": [], "caveats": [],
        },
    })


class LedgerDisclosureGuardTests(unittest.TestCase):
    def setUp(self):
        self.store = GoalStore(tempfile.mkdtemp(prefix="ledgerguard_"))
        self.goal = self.store.create_goal("g", "o")

    def _append(self, ev):
        return self.store.append_public_event(self.goal.goal_id, ev[0], ev[1])

    # --- (b) mantissa quantization ---
    def test_card_metric_high_precision_blocked(self):
        with self.assertRaises(PublicReleaseError) as e:
            self._append(_card_event(metrics={"n_rows": 200},
                                     tables=[{"rows": [{"split": "test", "n": 200, "auc": 0.8765432109}]}]))
        self.assertIn("over_precise_metric", str(e.exception))

    def test_card_metric_low_precision_and_boundary_ok(self):
        # 3 decimals and exactly 6 decimals are accepted.
        self._append(_card_event(tables=[{"rows": [{"split": "train", "n": 50, "auc": 0.876}]}]))
        self._append(_card_event(tables=[{"rows": [{"split": "val", "n": 60, "auc": 0.123456}]}]))

    def test_report_section_high_precision_blocked(self):
        with self.assertRaises(PublicReleaseError) as e:
            self._append(_report_event({"auc": 0.8765432109}))
        self.assertIn("over_precise_metric", str(e.exception))

    # --- (c) cross-release differencing ---
    def test_cross_release_int_small_delta_blocked_both_orderings(self):
        self._append(_card_event(metrics={"n_rows": 100}, scope="dataset:cohort"))
        with self.assertRaises(PublicReleaseError) as e:
            self._append(_card_event(metrics={"n_rows": 97}, scope="dataset:cohort"))
        self.assertIn("cross_release_differencing", str(e.exception))

    def test_cross_release_float_small_delta_blocked(self):
        self._append(_card_event(metrics={"n_rows": 100.0}, scope="dataset:cohort"))
        with self.assertRaises(PublicReleaseError):
            self._append(_card_event(metrics={"n_rows": 97.0}, scope="dataset:cohort"))

    def test_cross_release_equal_total_allowed(self):
        self._append(_card_event(metrics={"n_rows": 100}, scope="dataset:cohort"))
        self._append(_card_event(metrics={"n_rows": 100}, scope="dataset:cohort"))  # delta 0 -> allowed

    def test_cross_release_large_delta_allowed(self):
        self._append(_card_event(metrics={"n_rows": 100}, scope="dataset:cohort"))
        self._append(_card_event(metrics={"n_rows": 90}, scope="dataset:cohort"))  # delta 10 >= tau

    def test_cross_release_empty_scope_skipped(self):
        # documented residual: without an explicit scope the guard does not fire.
        self._append(_card_event(metrics={"n_rows": 100}))
        self._append(_card_event(metrics={"n_rows": 97}))

    def test_cross_release_different_scope_allowed(self):
        self._append(_card_event(metrics={"n_rows": 100}, scope="dataset:a"))
        self._append(_card_event(metrics={"n_rows": 97}, scope="dataset:b"))


if __name__ == "__main__":
    unittest.main()
