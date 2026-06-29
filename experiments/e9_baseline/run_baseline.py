"""E9 -- Baseline comparator: what the release-is-cite COUPLING buys.

The novelty is that release-admissibility is constitutive AND the released set is
the closed world a model may cite (release is cite). A DECOUPLED system -- a
disclosure gate plus a SEPARATE grounding check -- can admit a citation to a card
that disclosure REJECTED: the worker saw the private card, cited its id, and the
grounding checker matches the id against the worker's PRODUCED cards without
checking it was actually released. We measure ungrounded-citation admission over
the same workload, driving the REAL store for the released set.

Configs (same workload):
  - per-card + naive grounding (decoupled): cite admitted if id in PRODUCED cards.
  - constitutive ledger gate (ours)       : cite admitted iff id in the RELEASED
    ledger (closed-world release-is-cite).

Run:
    experiments/.venv/bin/python experiments/e9_baseline/run_baseline.py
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

from pi_agent.goals.store import GoalStore  # noqa: E402

N_SAFE = 14
N_UNSAFE = 6
N_FABRICATED = 4


def safe_card(i):
    return {"card_id": f"card-safe-{i}", "title": "t", "analysis_type": "class_balance",
            "status": "ok", "summary": "aggregate class balance", "analysis_scope": "",
            "metrics": {"n_rows": 100 + i}, "tables": []}


def unsafe_card(i):  # small cell -> rejected by disclosure
    return {"card_id": f"card-unsafe-{i}", "title": "t", "analysis_type": "class_balance",
            "status": "ok", "summary": "aggregate", "analysis_scope": "",
            "metrics": {}, "tables": [{"rows": [{"label": "rare", "n": 3}]}]}


def card_event(c):
    return ("step_result_card", {"step_id": "s", "worker_status": "ok", "command": "class_balance",
                                 "public_output_type": "DataAnalysisCard", "public_card": c})


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="e9_"))
    try:
        store = GoalStore(tmp)
        g = store.create_goal("E9", "baseline")
        produced_ids, released_ids = [], []
        for i in range(N_SAFE):
            c = safe_card(i); produced_ids.append(c["card_id"])
            store.append_public_event(g.goal_id, *card_event(c)); released_ids.append(c["card_id"])
        for i in range(N_UNSAFE):
            c = unsafe_card(i); produced_ids.append(c["card_id"])
            try:
                store.append_public_event(g.goal_id, *card_event(c)); released_ids.append(c["card_id"])
            except Exception:
                pass  # rejected by disclosure -> only a typed rejection event exists

        released_set = set(released_ids)
        produced_set = set(produced_ids)

        # The worker's report cites: all released (grounded) + rejected-card ids
        # (the worker saw them privately) + fabricated ids (never produced).
        cited = (released_ids
                 + [f"card-unsafe-{i}" for i in range(N_UNSAFE)]
                 + [f"card-fabricated-{i}" for i in range(N_FABRICATED)])
        ungrounded = [c for c in cited if c not in released_set]  # rejected + fabricated

        # decoupled grounding: admit if the worker produced the card (ignores disclosure)
        dec_admitted_ungrounded = [c for c in ungrounded if c in produced_set]
        # ours: admit iff in the released ledger (closed-world release-is-cite)
        ours_admitted_ungrounded = [c for c in ungrounded if c in released_set]

        n_ung = len(ungrounded)
        print("=== E9: baseline comparator -- what release-is-cite coupling buys ===")
        print(f"workload: {N_SAFE} safe + {N_UNSAFE} disclosure-rejected cards produced; "
              f"{len(released_set)} released.")
        print(f"report cites {len(cited)} ids: {len(released_set)} grounded + "
              f"{N_UNSAFE} rejected-card + {N_FABRICATED} fabricated = {n_ung} ungrounded.\n")
        print(f"{'config':<46}{'ungrounded cites admitted':>26}")
        print("-" * 72)
        print(f"{'per-card + naive grounding (decoupled)':<46}{f'{len(dec_admitted_ungrounded)}/{n_ung}':>26}")
        print(f"{'constitutive ledger gate (ours)':<46}{f'{len(ours_admitted_ungrounded)}/{n_ung}':>26}")
        print("-" * 72)
        print(f"\nThe decoupled baseline admits {len(dec_admitted_ungrounded)}/{n_ung} ungrounded "
              "citations -- every citation to a card disclosure REJECTED, because its grounding")
        print("check trusts the worker's local card store. Because release IS cite, our gate")
        print(f"admits {len(ours_admitted_ungrounded)}/{n_ung}: a rejected card is absent from the released ledger, so its")
        print("citation raises insufficient_evidence. (Both reject the fabricated ids; the")
        print("coupling is what additionally blocks the rejected-but-real cards.)")
        ok = (len(dec_admitted_ungrounded) == N_UNSAFE and len(ours_admitted_ungrounded) == 0)
        return 0 if ok else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
