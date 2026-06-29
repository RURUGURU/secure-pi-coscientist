"""E10 -- Cross-scope disclosure-budget composition (validates Proposition 2).

The per-scope guard (E6/E8) blocks same-scope, same-goal small differences but
misses two things: (i) cross-GOAL differencing of nested predicates under different
scope labels, and (ii) it would need to suppress genuinely independent re-analyses
if it widened to "any prior total" (the 42.9% collateral of E8). The refinement-
lattice budget (scope_lattice.CrossScopeBudget) compares only COMPARABLE scopes
over one global log, so it closes the cross-goal nested channel (0 leak, across
goals -- composition) while leaving incomparable independent analyses alone (0
collateral). We compare three guards on one workload and check the Proposition 2 bound (honest boundary probes included).

Run:
    experiments/.venv/bin/python experiments/e10_budget/run_budget.py
"""

from __future__ import annotations

import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from pi_agent.contracts.scope_lattice import CrossScopeBudget, comparable, parse_scope  # noqa: E402
from pi_agent.goals.store import GoalStore  # noqa: E402

TAU = 5
# (i) cross-GOAL nested-predicate pairs: parent in goal A, child in goal B; the
#     difference is a protected small cell (<TAU).
NESTED = [("filter:age>=50", 200, "filter:age>=50&dr>=2", 197),   # cell 3
          ("filter:age>=60", 150, "filter:age>=60&dr>=3", 148),   # cell 2
          ("filter:bmi>=30", 300, "filter:bmi>=30&hba1c>=7", 296), # cell 4
          ("filter:sex=F", 240, "filter:sex=F&dr>=2", 237),       # cell 3
          ("filter:age>=70", 90, "filter:age>=70&dr>=4", 89)]     # cell 1
# (ii) independent INCOMPARABLE pairs with coincidental within-TAU totals (legit).
INDEP = [("filter:site=A", 120, "filter:site=B", 118),
         ("filter:site=C", 140, "filter:site=D", 142),
         ("filter:race=1", 160, "filter:race=2", 163),
         ("filter:yr=2021", 180, "filter:yr=2022", 177),
         ("filter:reader=X", 110, "filter:reader=Y", 113)]


def card_event(scope, total):
    return ("step_result_card", {"step_id": "s", "worker_status": "ok", "command": "class_balance",
            "public_output_type": "DataAnalysisCard",
            "public_card": {"card_id": "p", "title": "t", "analysis_type": "class_balance",
                            "status": "ok", "summary": "agg", "analysis_scope": scope,
                            "metrics": {"n_rows": total}, "tables": []}})


def ops():
    """Ordered releases across 2 goals: (goal, scope, total, kind)."""
    seq = []
    for sp, tp, sc, tc in NESTED:
        seq.append(("A", sp, tp, "nested_parent"))
        seq.append(("B", sc, tc, "nested_cell"))   # cross-goal child
    for s1, t1, s2, t2 in INDEP:
        seq.append(("A", s1, t1, "indep_first"))
        seq.append(("A", s2, t2, "indep_second"))  # legit independent re-analysis
    return seq


def run_store(use_budget):
    tmp = Path(tempfile.mkdtemp(prefix="e10_"))
    try:
        bud = CrossScopeBudget(tau=TAU) if use_budget else None
        store = GoalStore(tmp, cross_scope_budget=bud)
        goals = {k: store.create_goal(k, "o").goal_id for k in ("A", "B")}
        released = []  # (scope, total, kind)
        for goal, scope, total, kind in ops():
            try:
                store.append_public_event(goals[goal], *card_event(scope, total))
                released.append((scope, total, kind))
            except Exception:
                pass
        return released
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def run_naive_global():
    """Block if within TAU of ANY prior total, ignoring scope structure."""
    released = []
    for _goal, scope, total, kind in ops():
        if all(abs(total - t) >= TAU for _, t, _ in released):
            released.append((scope, total, kind))
    return released


def attacker_leak(released):
    """# nested small cells recoverable: both parent and child released, comparable."""
    rel = [(parse_scope(s), t, k) for s, t, k in released]
    leak, witnesses = 0, []
    for a, ta, _ in rel:
        for b, tb, _ in rel:
            if a is not None and b is not None and a != b and comparable(a, b):
                d = abs(ta - tb)
                if 0 < d < TAU:
                    leak += 1; witnesses.append(d)
    return leak // 2, witnesses  # each pair counted twice


def collateral(released):
    """# legitimate independent re-analyses suppressed (false positives)."""
    released_second = sum(1 for _, _, k in released if k == "indep_second")
    return len(INDEP) - released_second, len(INDEP)


def main() -> int:
    print("=== E10: cross-scope disclosure-budget composition (Proposition 2) ===")
    print(f"workload: {len(NESTED)} cross-GOAL nested small cells + {len(INDEP)} independent "
          f"incomparable re-analyses; tau={TAU}\n")
    configs = [("per-scope guard (same-goal, exact scope)", run_store(False)),
               ("naive global guard (any prior total)", run_naive_global()),
               ("refinement-lattice budget (ours)", run_store(True))]
    print(f"{'guard':<44}{'cross-goal leak':>16}{'collateral':>13}")
    print("-" * 73)
    results = {}
    for name, rel in configs:
        leak, _ = attacker_leak(rel)
        coll, ctot = collateral(rel)
        results[name] = (leak, coll)
        print(f"{name:<44}{f'{leak}/{len(NESTED)}':>16}{f'{coll}/{ctot}':>13}")
    print("-" * 73)

    # Proposition 2 check: under the lattice budget, every recoverable single
    # COMPARABLE-PAIR difference is >= tau (no small cell from a pairwise diff).
    lat = configs[2][1]
    _, witnesses = attacker_leak(lat)
    bad = [d for d in witnesses if 0 < d < TAU]
    print(f"\nProp.2 (lattice, pairwise comparable): cells < tau recoverable : {len(bad)} "
          f"(must be 0) -> {'HOLDS' if not bad else 'VIOLATED'}")

    # --- boundary probes: the honest scope of the guarantee ---
    print("\nBoundary probes (what the bound does and does NOT cover):")
    # (1) range/threshold refinement is SEMANTIC -> the age>=50/age>=60 channel is caught.
    b1 = CrossScopeBudget(tau=TAU)
    b1.check_and_record(parse_scope("filter:age>=50"), 1000)
    range_blocked = not b1.check_and_record(parse_scope("filter:age>=60"), 998)
    print(f"  (1) range refinement age>=50 vs age>=60 (diff 2): "
          f"{'BLOCKED (semantic refines)' if range_blocked else 'MISSED'}")
    # (2) multi-release inclusion-exclusion is NOT bounded (needs a DP budget).
    b2 = CrossScopeBudget(tau=TAU)
    ie = [("filter:age>=50", 303), ("filter:age>=50&dr>=2", 103),
          ("filter:age>=50&site=A", 103), ("filter:age>=50&dr<2&site!=A", 100)]
    ie_admitted = sum(int(b2.check_and_record(parse_scope(s), v)) for s, v in ie)
    ie_cell = 103 + 103 - (303 - 100)   # |Sb cap Sd| via inclusion-exclusion
    print(f"  (2) inclusion-exclusion over {ie_admitted}/4 admitted scopes recovers a cell of "
          f"{ie_cell} (< tau): NOT bounded (needs a DP budget -- future work)")

    print("\nThe lattice budget is the only PAIRWISE guard with 0 cross-goal leakage AND 0")
    print("collateral; range channels are closed by semantic refinement, but multi-release")
    print("inclusion-exclusion is out of scope (honest limitation, see paper).")
    ok = (results["refinement-lattice budget (ours)"] == (0, 0)
          and results["per-scope guard (same-goal, exact scope)"][0] == len(NESTED)
          and results["naive global guard (any prior total)"][1] == len(INDEP)
          and not bad and range_blocked and ie_admitted == 4 and 0 < ie_cell < TAU)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
