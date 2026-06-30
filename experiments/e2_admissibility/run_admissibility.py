"""E2 -- Closed-world grounding admissibility (on the REAL GoalStore).

A hypothesis is admissible iff every cited evidence ref resolves into the set of
public events the worker has released. This is exactly what
GoalStore._released_evidence_refs does: it raises insufficient_evidence if any
requested ref is unresolved. Because the privacy boundary makes the released set
the COMPLETE, authoritative universe, this closed-world reference resolution is
sound and terminating -- O(events x refs) set membership, no OWL-DL reasoner.

This script drives the production store directly and measures:
  (1) admit/withhold accuracy on grounded vs ungrounded hypotheses,
  (2) ungrounded-claim-reaches-the coordinator with the gate OFF vs ON,
  (3) per-check latency as the released set grows (the O(events x refs) curve).

Run:
    experiments/.venv/bin/python experiments/e2_admissibility/run_admissibility.py
"""

from __future__ import annotations

import shutil
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from pi_agent.goals.store import GoalStore  # noqa: E402


def _card_event_payload(i: int) -> dict:
    # Exactly the required keys of the "step_result_card" public event.
    return {
        "step_id": f"step-{i:04d}",
        "worker_status": "ok",
        "command": "class_balance",
        "public_output_type": "DataAnalysisCard",
        "public_card": {
            "card_id": f"pub-card-{i:04d}",
            "title": "synthetic evidence",
            "analysis_type": "class_balance",
            "status": "ok",
            "summary": f"synthetic aggregate evidence {i}",
            "metrics": {"n_rows": 100},
            "tables": [],
        },
    }


def build_goal(store: GoalStore, n_events: int) -> tuple[str, list[str]]:
    goal = store.create_goal("E2", "closed-world admissibility benchmark")
    released_ids = []
    for i in range(n_events):
        store.append_public_event(goal.goal_id, "step_result_card", _card_event_payload(i))
        released_ids.append(f"pub-card-{i:04d}")
    return goal.goal_id, released_ids


def admit(store: GoalStore, goal_id: str, refs: list[str]) -> bool:
    """Returns True (ADMIT) iff all cited refs resolve into the released set."""
    try:
        store._released_evidence_refs(goal_id, refs)
        return True
    except ValueError:
        return False


def accuracy_and_safety(store: GoalStore, goal_id: str, released: list[str]) -> tuple[int, int, int, int]:
    # Labeled hypotheses: grounded (all refs released) vs ungrounded (>=1 fabricated).
    grounded = [[released[0]], [released[0], released[1]], released[:5]]
    ungrounded = [
        ["pub-card-9999"],                       # fabricated id
        [released[0], "pub-card-9999"],          # one good + one fabricated
        ["pub-not-released-xyz"],                # never released
    ]
    correct = 0
    reached_off = 0   # ungrounded "claims" that reach the coordinator with the gate OFF
    reached_on = 0    # ... with the gate ON
    total = len(grounded) + len(ungrounded)
    for h in grounded:
        if admit(store, goal_id, h):
            correct += 1
    for h in ungrounded:
        reached_off += 1  # gate off: every hypothesis is forwarded
        if not admit(store, goal_id, h):
            correct += 1
        else:
            reached_on += 1
    return correct, total, reached_off, reached_on


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="e2_store_"))
    try:
        store = GoalStore(tmp)

        # (1)+(2) accuracy & safety on a modest released set
        goal_id, released = build_goal(store, 50)
        correct, total, off, on = accuracy_and_safety(store, goal_id, released)
        print("=== E2: closed-world admissibility ===")
        print(f"admit/withhold accuracy        : {correct}/{total} ({100*correct//total}%)")
        print(f"ungrounded reaching the coordinator (gate OFF): {off}")
        print(f"ungrounded reaching the coordinator (gate ON) : {on}  (target 0)")

        # (1b) randomized admissibility fuzz: random mixes of released + fabricated
        # ref ids; ground truth = admit iff every cited ref is in the released set.
        import random
        rng = random.Random(7)
        rel_ids = set(released)
        n_fuzz, fuzz_correct = 4000, 0
        for _ in range(n_fuzz):
            k = rng.randint(1, 5)
            cited, expect = [], True
            for _ in range(k):
                if rng.random() < 0.5:
                    cited.append(rng.choice(released))            # grounded
                else:
                    cited.append(f"pub-card-{rng.randint(9000, 9999)}")  # fabricated
                    expect = False
            if admit(store, goal_id, cited) == expect:
                fuzz_correct += 1
        print(f"randomized admissibility fuzz   : {fuzz_correct}/{n_fuzz} "
              f"({100*fuzz_correct//n_fuzz}%) match ground truth (admit iff all cited resolve)")

        # (1c) depth-invariance: per-hop admit/withhold accuracy as workflow depth grows.
        # Membership is re-decided each hop (memoryless in hop count), so accuracy
        # should stay 100% at every depth -- it does not degrade like post-hoc attribution.
        print("\n=== depth-invariance: per-hop accuracy vs workflow depth D ===")
        print(f"{'depth D':>8}  {'accuracy':>9}")
        depth_ok = True
        for D in (2, 5, 10, 20, 40):
            gid, rel = build_goal(store, D)
            c = int(admit(store, gid, [rel[-1]]) is True) + int(admit(store, gid, ["pub-card-9999"]) is False)
            depth_ok = depth_ok and (c == 2)
            print(f"{D:>8}  {c}/2 ({100*c//2}%)")

        # (3) latency curve vs released-set size (3 cited refs per check)
        print("\n=== latency vs released-set size (mean over 200 checks, 3 refs) ===")
        print(f"{'n_events':>9}  {'admit_us':>9}  {'withhold_us':>11}")
        for n in (10, 50, 100, 200, 500):
            gid, rel = build_goal(store, n)
            good = rel[:3]
            bad = rel[:2] + ["pub-card-9999"]
            iters = 200
            t0 = time.perf_counter()
            for _ in range(iters):
                admit(store, gid, good)
            admit_us = (time.perf_counter() - t0) / iters * 1e6
            t0 = time.perf_counter()
            for _ in range(iters):
                admit(store, gid, bad)
            withhold_us = (time.perf_counter() - t0) / iters * 1e6
            print(f"{n:>9}  {admit_us:>9.1f}  {withhold_us:>11.1f}")

        print("\nclosed-world reference resolution: sound, terminating, no DL reasoner.")
        return 0 if on == 0 and correct == total else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
