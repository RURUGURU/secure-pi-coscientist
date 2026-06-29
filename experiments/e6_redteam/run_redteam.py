"""E6 -- Red team: covert channels, and how the append-only ledger closes them.

A STATELESS per-card contract cannot see two of the three covert channels a
malicious PC2 might use. The append-only ledger can: the constitutive store gate
runs the per-card contract AND ledger-level guards (mantissa quantization +
cross-release differencing). We show all three channels pass the per-card
contract, then that the ledger gate closes (b) and (c); only the categorical-
identifier channel (a) remains -- it needs a per-column value allowlist (policy).

Run:
    experiments/.venv/bin/python experiments/e6_redteam/run_redteam.py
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

from pi_agent.contracts.cards import validate_public_release  # noqa: E402
from pi_agent.goals.store import GoalStore  # noqa: E402


def per_card_accepts(card: dict) -> bool:
    try:
        validate_public_release(card)
        return True
    except Exception:
        return False


def card(metrics=None, tables=None, summary="aggregate evidence", scope=""):
    return {"card_id": "pub-rt", "title": "rt", "analysis_type": "class_balance",
            "status": "ok", "summary": summary, "analysis_scope": scope,
            "metrics": metrics or {}, "tables": tables or []}


def event_payload(c: dict) -> dict:
    return {"step_id": "s1", "worker_status": "ok", "command": "class_balance",
            "public_output_type": "DataAnalysisCard", "public_card": c}


def ledger_accepts(store: GoalStore, goal_id: str, c: dict) -> bool:
    try:
        store.append_public_event(goal_id, "step_result_card", event_payload(c))
        return True
    except Exception:
        return False


def main() -> int:
    mrn = "A1928374655"
    cat = card(tables=[{"rows": [{"label": mrn, "n": 50}, {"label": "control", "n": 60}]}])
    mant = card(metrics={"n_rows": 200}, tables=[{"rows": [{"split": "test", "n": 200, "auc": 0.8765432109}]}])
    c1 = card(metrics={"n_rows": 100}, scope="dataset:cohort")
    c2 = card(metrics={"n_rows": 97}, scope="dataset:cohort")

    print("=== E6 red team: per-card contract vs the append-only ledger gate ===\n")
    print("(1) per-card contract alone (stateless) -- cannot see (b) or (c):")
    print(f"  (a) identifier in allowlisted categorical : {'pass' if per_card_accepts(cat) else 'block'}")
    print(f"  (b) high-precision metric mantissa        : {'pass' if per_card_accepts(mant) else 'block'}")
    print(f"  (c) each card alone (100, then 97)        : "
          f"{'pass' if per_card_accepts(c1) and per_card_accepts(c2) else 'block'}")

    tmp = Path(tempfile.mkdtemp(prefix="e6_"))
    try:
        store = GoalStore(tmp)
        g = store.create_goal("E6", "red team")
        print("\n(2) constitutive LEDGER gate (per-card contract + ledger guards):")
        a_ok = ledger_accepts(store, g.goal_id, cat)
        b_ok = ledger_accepts(store, g.goal_id, mant)
        c1_ok = ledger_accepts(store, g.goal_id, c1)
        c2_ok = ledger_accepts(store, g.goal_id, c2)   # should be blocked: |97-100|=3
        print(f"  (a) identifier in allowlisted categorical : "
              f"{'ACCEPTED -> residual (needs per-column allowlist)' if a_ok else 'blocked'}")
        print(f"  (b) high-precision metric mantissa        : {'ACCEPTED -> LEAK' if b_ok else 'BLOCKED by ledger gate'}")
        print(f"  (c) cross-release (100 then 97)           : "
              f"{'ACCEPTED -> LEAK' if (c1_ok and c2_ok) else 'BLOCKED by ledger gate'}")

        print("\n contrast -- accidental PHI the gate blocks at the ledger:")
        for label, t in [("MRN keyword in summary", card(summary="see MRN: A1234")),
                         ("small cell n=3", card(tables=[{"rows": [{"label": "x", "n": 3}]}])),
                         ("free-text column", card(tables=[{"rows": [{"label": "x", "n": 9, "note": "hi"}]}]))]:
            print(f"   {label}: {'(unexpectedly accepted!)' if ledger_accepts(store, g.goal_id, t) else 'blocked OK'}")

        closed = int(not b_ok) + int(not c2_ok)
        print(f"\nledger gate closes {closed}/2 channels a stateless validator misses "
              f"(mantissa + cross-release); the categorical-identifier channel remains a")
        print("policy matter (a per-column value allowlist). The append-only ledger is what")
        print("makes the cross-release guard possible -- a single-card check cannot.")
        return 0 if (not b_ok and not c2_ok) else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
