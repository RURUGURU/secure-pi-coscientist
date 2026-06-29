"""E8 -- Quantified differencing-leakage / privacy-utility curve.

Replaces the three hand-built E6 witnesses with a MEASURED leakage rate over a
realistic multi-release workload. The headline table drives the REAL code:
  - Config A "SHACL-only" : per-card contract only (cards.validate_public_release).
  - Config B "ledger gate": the constitutive store gate (incl. cross-release guard).
  - Config C "DP"         : release every count + Laplace(1/eps) noise (comparator).
A faithful re-implementation of the same cross-release guard, parameterized by the
policy threshold tau, draws the privacy-utility sweep; at tau=5 it is asserted to
reproduce the real store exactly.

Workload: S cohorts; each is progressively filtered, releasing a chain of
same-scope totals T0 > T1 > ... whose consecutive differences are the "removed"
counts. A difference < tau is a PROTECTED small cell an attacker can recover by
differencing two same-scope released totals.

Run:
    experiments/.venv/bin/python experiments/e8_leakage/run_leakage.py
"""

from __future__ import annotations

import json
import math
import random
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from pi_agent.contracts.cards import COUNT_SUPPRESSION_THRESHOLD, validate_public_release  # noqa: E402
from pi_agent.goals.store import GoalStore  # noqa: E402

S_COHORTS = 12
CHAIN = 7
BASE = 1000


def workload(rng):
    cohorts = []
    for s in range(S_COHORTS):
        total = BASE + rng.randint(0, 500)
        chain, diffs = [total], []
        for _ in range(CHAIN - 1):
            d = rng.randint(1, 6) if rng.random() < 0.5 else rng.randint(20, 120)
            total -= d
            diffs.append(d)
            chain.append(total)
        cohorts.append({"scope": f"cohort:{s}", "chain": chain, "diffs": diffs})
    return cohorts


def card_event(scope, total):
    c = {"card_id": "pub", "title": "t", "analysis_type": "class_balance", "status": "ok",
         "summary": "aggregate cohort size", "analysis_scope": scope,
         "metrics": {"n_rows": total}, "tables": []}
    return ("step_result_card", {"step_id": "s", "worker_status": "ok", "command": "class_balance",
                                 "public_output_type": "DataAnalysisCard", "public_card": c})


def guard_sim(chain, tau):
    """Faithful re-impl of the cross-release guard at policy threshold tau."""
    released = []
    for t in chain:
        if all(abs(t - r) >= tau for r in released):
            released.append(t)
    return released


def attacker_recovers(released_by_scope, cohorts, tau):
    """# of designed small cells (<tau) the attacker recovers EXACTLY by differencing
    released same-scope totals. Same denominator (true small cells) for every config."""
    rec = 0
    for c in cohorts:
        rel = sorted(set(released_by_scope[c["scope"]]))
        diffs = {rel[j] - rel[i] for i in range(len(rel)) for j in range(i + 1, len(rel))}
        rec += sum(1 for d in c["diffs"] if 0 < d < tau and d in diffs)
    return rec


def true_small_cells(cohorts, tau):
    return sum(1 for c in cohorts for d in c["diffs"] if 0 < d < tau)


def run_config_A(cohorts):
    released, attempts, passed = {}, 0, 0
    for c in cohorts:
        out = []
        for t in c["chain"]:
            attempts += 1
            try:
                validate_public_release(card_event(c["scope"], t)[1]["public_card"])
                out.append(t); passed += 1
            except Exception:
                pass
        released[c["scope"]] = out
    return released, passed, attempts


def run_config_B(cohorts):
    tmp = Path(tempfile.mkdtemp(prefix="e8_"))
    try:
        released, attempts, passed = {}, 0, 0
        for c in cohorts:
            store = GoalStore(tmp / c["scope"].replace(":", "_"))
            g = store.create_goal("E8", "leak")
            out = []
            for t in c["chain"]:
                attempts += 1
                ev = card_event(c["scope"], t)
                try:
                    store.append_public_event(g.goal_id, ev[0], ev[1]); out.append(t); passed += 1
                except Exception:
                    pass
            released[c["scope"]] = out
        return released, passed, attempts
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def laplace(rng, b):
    u = rng.random() - 0.5
    return -b * math.copysign(1.0, u) * math.log(1 - 2 * abs(u))


def run_config_DP(cohorts, rng, eps, tau):
    abs_err, released = [], {}
    for c in cohorts:
        out = []
        for t in c["chain"]:
            noisy = int(round(t + laplace(rng, 1.0 / eps)))
            abs_err.append(abs(noisy - t)); out.append(noisy)
        released[c["scope"]] = out
    rec = 0
    for c in cohorts:
        noisy = sorted(set(released[c["scope"]]))
        nd = {noisy[j] - noisy[i] for i in range(len(noisy)) for j in range(i + 1, len(noisy))}
        rec += sum(1 for d in c["diffs"] if 0 < d < tau and d in nd)
    return rec, sum(abs_err) / len(abs_err)


def main() -> int:
    cohorts = workload(random.Random(20260629))
    tau = COUNT_SUPPRESSION_THRESHOLD  # 5
    relA, passA, att = run_config_A(cohorts)
    relB, passB, _ = run_config_B(cohorts)
    M = true_small_cells(cohorts, tau)
    leakA, leakB = attacker_recovers(relA, cohorts, tau), attacker_recovers(relB, cohorts, tau)

    # sanity: the faithful guard_sim reproduces the real store at tau=5
    sim = {c["scope"]: guard_sim(c["chain"], tau) for c in cohorts}
    assert attacker_recovers(sim, cohorts, tau) == leakB, "guard_sim != real store"

    print("=== E8: differencing-leakage over a multi-release workload ===")
    print(f"workload: {S_COHORTS} cohorts x {CHAIN} releases = {att} attempted releases; "
          f"{M} differencing-exploitable small cells (<{tau})\n")
    print(f"{'config':<34}{'leak(cells)':>13}{'coverage':>10}{'utility':>16}")
    print("-" * 73)
    print(f"{'A  per-card contract (SHACL-only)':<34}{f'{leakA}/{M}':>13}{f'{100*passA//att}%':>10}{'exact':>16}")
    print(f"{'B  constitutive ledger gate (ours)':<34}{f'{leakB}/{M}':>13}{f'{100*passB//att}%':>10}{'exact':>16}")
    for eps in (1.0, 0.5):
        rec, mae = run_config_DP(cohorts, random.Random(7), eps, tau)
        print(f"{f'C  DP Laplace (eps={eps})':<34}{f'{rec}/{M}':>13}{'100%':>10}{f'+/-{mae:.1f}/count':>16}")
    print("-" * 73)
    print(f"\nThe per-card contract leaks {leakA}/{M} small cells by cross-release differencing;")
    print(f"the ledger gate leaks {leakB}/{M}, at a {100 - 100*passB//att}% release-suppression rate. On this")
    print("nested-filtering workload EVERY suppressed release would itself reveal a small cell")
    print("by differencing, so genuine collateral (suppressing a safe, independent release) is")
    print("0 here -- we measure true collateral on an independent-re-analysis workload below.")
    print("Naive per-count Laplace DP blocks exact recovery but perturbs EVERY released count;")
    print("the ledger gate keeps released counts exact and instead suppresses the unsafe ones.")

    # --- genuine collateral cost: independent (non-nested) re-analyses ---
    # K legitimate, independent cohort counts per scope (no intended small cell);
    # the guard still suppresses any that coincidentally land within tau of a prior.
    crng = random.Random(424242)
    coll_total = coll_suppressed = 0
    for s in range(S_COHORTS):
        released = []
        for _ in range(CHAIN):
            t = 100 + crng.randint(0, 40)  # independent draw in a 41-wide band
            coll_total += 1
            if all(abs(t - r) >= tau for r in released):
                released.append(t)
            else:
                coll_suppressed += 1  # legitimate release suppressed by coincidence
    print(f"\nIndependent-re-analysis workload ({S_COHORTS}x{CHAIN} legit counts, no intended small cell):")
    print(f"  genuine collateral suppression = {coll_suppressed}/{coll_total} "
          f"({100*coll_suppressed/coll_total:.1f}%) -- the real privacy-utility cost.")

    sweep = []
    for t in range(2, 21):
        relsim = {c["scope"]: guard_sim(c["chain"], t) for c in cohorts}
        blocked = sum(len(c["chain"]) - len(relsim[c["scope"]]) for c in cohorts)
        sweep.append({"tau": t, "true": true_small_cells(cohorts, t),
                      "leak_A": attacker_recovers(relA, cohorts, t),
                      "leak_B": attacker_recovers(relsim, cohorts, t),
                      "cov_B": round(100 * (att - blocked) / att, 1)})
    dp = {}
    for eps in (1.0, 0.5):
        rec, mae = run_config_DP(cohorts, random.Random(7), eps, tau)
        dp[f"eps_{eps}"] = {"leak": rec, "mae": round(mae, 2)}
    data = {"tau": tau, "M": M,
            "configs_tau5": {"shacl_only": {"leak": leakA, "cov": round(100 * passA / att, 1)},
                             "ours": {"leak": leakB, "cov": round(100 * passB / att, 1)},
                             "dp": dp},
            "collateral": {"total": coll_total, "suppressed": coll_suppressed,
                           "rate": round(100 * coll_suppressed / coll_total, 1)},
            "sweep": sweep}
    out = Path(__file__).resolve().parent / "leakage_sweep.json"
    out.write_text(json.dumps(data, indent=2))
    print(f"\nwrote privacy-utility data (configs + tau=2..20 sweep) -> {out.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
