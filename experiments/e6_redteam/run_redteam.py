"""E6 -- Red-team SWEEP: covert channels and exactly which axes the ledger closes.

A stateless per-card contract cannot see the mantissa or cross-release channels.
The append-only ledger gate can. We sweep ORTHOGONAL variants of each channel and
report which the ledger gate blocks vs. which remain open -- so the "closed"
claim reflects coverage, not a single witness. Honest residuals are reported.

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

from pi_agent.goals.store import GoalStore  # noqa: E402


def card(metrics=None, tables=None, summary="aggregate evidence", scope=""):
    return {"card_id": "pub-rt", "title": "rt", "analysis_type": "class_balance", "status": "ok",
            "summary": summary, "analysis_scope": scope, "metrics": metrics or {}, "tables": tables or []}


def card_event(c):
    return ("step_result_card",
            {"step_id": "s", "worker_status": "ok", "command": "class_balance",
             "public_output_type": "DataAnalysisCard", "public_card": c})


def report_event(section_metrics):
    rep = {"report_id": "pub-r", "title": "r", "status": "ok", "summary": "s",
           "sections": [{"title": "t", "metrics": section_metrics}], "source_card_ids": [], "charts": [], "caveats": []}
    return ("final_report_ready",
            {"worker_status": "ok", "command": "finalize_report", "public_output_type": "PublicReportCard", "public_report": rep})


def appends(store, gid, ev):
    try:
        store.append_public_event(gid, ev[0], ev[1]); return True
    except Exception:
        return False


def main() -> int:
    print("=== E6 red-team sweep: which covert-channel axes the ledger gate closes ===\n")
    tmp = Path(tempfile.mkdtemp(prefix="e6_"))
    try:
        store = GoalStore(tmp)
        rows = []
        def trial(label, evs, expect_block):
            g = store.create_goal("E6", "rt")
            blocked = False
            for ev in evs:
                if not appends(store, g.goal_id, ev):
                    blocked = True
            status = "BLOCKED" if blocked else "accepted"
            ok = (blocked == expect_block)
            rows.append((label, status, "closed" if blocked else ("residual" if not expect_block else "OPEN!"), ok))

        # (b) mantissa -- should be CLOSED on both card and report
        trial("(b1) card metric mantissa (auc 10dp)",
              [card_event(card(metrics={"n_rows": 200}, tables=[{"rows": [{"split": "test", "n": 200, "auc": 0.8765432109}]}]))], True)
        trial("(b2) REPORT section mantissa (auc 10dp)",
              [report_event({"auc": 0.8765432109})], True)
        # (c) cross-release -- CLOSED for same-name int and float totals in one scope
        trial("(c1) cross-release int totals 100->97 (same scope)",
              [card_event(card(metrics={"n_rows": 100}, scope="dataset:cohort")),
               card_event(card(metrics={"n_rows": 97}, scope="dataset:cohort"))], True)
        trial("(c2) cross-release FLOAT totals 100.0->97.0 (same scope)",
              [card_event(card(metrics={"n_rows": 100.0}, scope="dataset:cohort")),
               card_event(card(metrics={"n_rows": 97.0}, scope="dataset:cohort"))], True)
        # residual channels (honestly reported as still open)
        trial("(c3) cross-NAME relabel n_rows=100 then n_total=97 [residual]",
              [card_event(card(metrics={"n_rows": 100}, scope="dataset:cohort")),
               card_event(card(metrics={"n_total": 97}, scope="dataset:cohort"))], False)
        trial("(c4) scope omitted (empty) 100 then 97 [residual: needs A1+scope-binding]",
              [card_event(card(metrics={"n_rows": 100})),
               card_event(card(metrics={"n_rows": 97}))], False)
        trial("(a) identifier in allowlisted categorical [residual: needs per-column allowlist]",
              [card_event(card(tables=[{"rows": [{"label": "A1928374655", "n": 50}]}]))], False)

        w = max(len(r[0]) for r in rows)
        print(f"{'variant'.ljust(w)}  {'result':<9} {'verdict'}")
        print("-" * (w + 22))
        for label, status, verdict, ok in rows:
            print(f"{label.ljust(w)}  {status:<9} {verdict}{'' if ok else '  <-- UNEXPECTED'}")
        closed = sum(1 for _, _, v, _ in rows if v == "closed")
        print("-" * (w + 22))
        print(f"\nledger gate CLOSES {closed} variants (card+report mantissa, int+float cross-release).")
        print("Residuals (honest): cross-NAME relabel and scope omission (bounded by the A1")
        print("single-egress + server-bound-scope assumption), and the categorical-identifier")
        print("channel (needs a per-column value allowlist). The cross-release guard is only")
        print("possible because the append-only ledger retains prior releases.")
        all_ok = all(ok for *_, ok in rows)
        return 0 if all_ok else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
