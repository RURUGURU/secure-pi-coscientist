from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from pi_agent.contracts.release import PublicReleaseError
from pi_agent.contracts.scope_lattice import (
    CrossScopeBudget, comparable, parse_scope, refines,
)
from pi_agent.goals.store import GoalStore


class ScopeLatticeTests(unittest.TestCase):
    def test_parse_scope(self):
        self.assertEqual(parse_scope("filter:age>=50&dr>=2"), frozenset({"age>=50", "dr>=2"}))
        self.assertEqual(parse_scope("filter:"), frozenset())
        self.assertIsNone(parse_scope("dataset:cohort"))  # opaque, not a predicate
        self.assertIsNone(parse_scope(None))

    def test_refines_and_comparable(self):
        a = frozenset({"age>=50", "dr>=2"})   # smaller record set (more constraints)
        b = frozenset({"age>=50"})            # larger record set
        c = frozenset({"site=A"})             # incomparable to b
        self.assertTrue(refines(a, b))        # records(a) subset-of records(b)
        self.assertFalse(refines(b, a))
        self.assertTrue(comparable(a, b))
        self.assertFalse(comparable(b, c))

    def test_semantic_threshold_refinement(self):
        # records(age>=60) subset-of records(age>=50): SEMANTIC, not atom-subset.
        self.assertTrue(refines(frozenset({"age>=60"}), frozenset({"age>=50"})))
        self.assertFalse(refines(frozenset({"age>=50"}), frozenset({"age>=60"})))
        self.assertTrue(comparable(frozenset({"age>=60"}), frozenset({"age>=50"})))
        # strict vs inclusive at the same bound
        self.assertTrue(refines(frozenset({"age>50"}), frozenset({"age>=50"})))
        self.assertFalse(refines(frozenset({"age>=50"}), frozenset({"age>50"})))
        # upper bounds and opposite directions
        self.assertTrue(refines(frozenset({"bmi<=25"}), frozenset({"bmi<=30"})))
        self.assertFalse(comparable(frozenset({"age>=50"}), frozenset({"age<=50"})))
        # equality point inside a half-line
        self.assertTrue(refines(frozenset({"age=70"}), frozenset({"age>=50"})))

    def test_threshold_counterexample_now_blocked(self):
        # The adversarial counterexample: age>=50 then age>=60 (diff 2) must be BLOCKED
        # now that comparability is semantic (was MISSED by lexical atom-subset).
        bud = CrossScopeBudget(tau=5)
        self.assertTrue(bud.check_and_record(frozenset({"age>=50"}), 1000))
        self.assertFalse(bud.check_and_record(frozenset({"age>=60"}), 998))

    def test_budget_blocks_comparable_small_delta(self):
        bud = CrossScopeBudget(tau=5)
        self.assertTrue(bud.check_and_record(frozenset({"age>=50"}), 200))
        # nested predicate, diff 3 -> reveals a cell of 3 -> blocked
        self.assertFalse(bud.check_and_record(frozenset({"age>=50", "dr>=2"}), 197))

    def test_budget_allows_incomparable_small_delta(self):
        bud = CrossScopeBudget(tau=5)
        self.assertTrue(bud.check_and_record(frozenset({"site=A"}), 200))
        # incomparable predicate, diff 3 -> not a single subset count -> allowed
        self.assertTrue(bud.check_and_record(frozenset({"site=B"}), 197))

    def test_budget_allows_comparable_large_delta(self):
        bud = CrossScopeBudget(tau=5)
        self.assertTrue(bud.check_and_record(frozenset({"age>=50"}), 200))
        self.assertTrue(bud.check_and_record(frozenset({"age>=50", "dr>=2"}), 150))  # diff 50

    def test_budget_persists_across_instances(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "budget.json"
            b1 = CrossScopeBudget(tau=5, path=p)
            self.assertTrue(b1.check_and_record(frozenset({"age>=50"}), 200))
            b2 = CrossScopeBudget(tau=5, path=p)  # reload
            self.assertFalse(b2.check_and_record(frozenset({"age>=50", "dr>=2"}), 197))

    # --- store integration: composition across goals ---
    def _card_event(self, scope, total):
        return ("step_result_card", {
            "step_id": "s", "worker_status": "ok", "command": "class_balance",
            "public_output_type": "DataAnalysisCard",
            "public_card": {"card_id": "p", "title": "t", "analysis_type": "class_balance",
                            "status": "ok", "summary": "agg", "analysis_scope": scope,
                            "metrics": {"n_rows": total}, "tables": []}})

    def test_store_cross_goal_nested_blocked(self):
        with tempfile.TemporaryDirectory() as d:
            bud = CrossScopeBudget(tau=5)
            store = GoalStore(d, cross_scope_budget=bud)
            g1 = store.create_goal("g1", "o")
            g2 = store.create_goal("g2", "o")
            store.append_public_event(g1.goal_id, *self._card_event("filter:age>=50", 200))
            # different goal, nested scope, diff 3 -> blocked by the shared budget
            with self.assertRaises(PublicReleaseError) as e:
                store.append_public_event(g2.goal_id, *self._card_event("filter:age>=50&dr>=2", 197))
            self.assertIn("cross_scope_differencing", str(e.exception))

    def test_store_incomparable_allowed(self):
        with tempfile.TemporaryDirectory() as d:
            bud = CrossScopeBudget(tau=5)
            store = GoalStore(d, cross_scope_budget=bud)
            g = store.create_goal("g", "o")
            store.append_public_event(g.goal_id, *self._card_event("filter:site=A", 200))
            store.append_public_event(g.goal_id, *self._card_event("filter:site=B", 197))  # ok

    def test_store_default_no_budget_unaffected(self):
        with tempfile.TemporaryDirectory() as d:
            store = GoalStore(d)  # no budget
            g = store.create_goal("g", "o")
            store.append_public_event(g.goal_id, *self._card_event("filter:age>=50", 200))
            store.append_public_event(g.goal_id, *self._card_event("filter:age>=50&dr>=2", 197))  # ok


if __name__ == "__main__":
    unittest.main()
