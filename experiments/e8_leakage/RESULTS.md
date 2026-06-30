# E8 results — Quantified differencing-leakage / privacy-utility curve

Reproduce:
```bash
experiments/.venv/bin/python experiments/e8_leakage/run_leakage.py
```

This replaces the three hand-built E6 witnesses with a **measured** leakage rate
over a realistic multi-release workload (12 cohorts × 7 progressively-filtered
releases = 84 attempted releases; 30 differencing-exploitable small cells < τ=5).
The attacker differences released same-scope totals to recover the removed counts.
Configs A and B drive the **real code** (`cards.validate_public_release` and the
`GoalStore` constitutive gate); a faithful re-implementation of the cross-release
guard (asserted equal to the real store at τ=5) draws the τ-sweep.

Run on 2026-06-29:

```
config                              leak(cells)  coverage         utility
A  per-card contract (SHACL-only)         30/30      100%           exact
B  constitutive ledger gate (ours)         0/30       70%           exact
C  DP Laplace (eps=1.0)                   21/30      100%    +/-0.8/count
C  DP Laplace (eps=0.5)                   14/30      100%    +/-1.9/count
```

Privacy-utility sweep (`leakage_sweep.json`), attacker = per-card vs ledger gate:

| τ | true small cells | leak A (SHACL-only) | leak B (ours) | coverage B |
|---|---|---|---|---|
| 2 | 10 | 10 | 0 | 89.3% |
| 5 | 30 | 30 | 0 | 70.2% |
| 8 | 38 | 38 | 0 | 60.7% |
| 11 | 38 | 38 | 0 | 58.3% |
| 20 | 38 | 38 | 0 | 54.8% |

## What this shows
- The **per-card contract leaks 30/30** designed small cells: each is a difference
  of two large, individually-safe same-scope totals — invisible to a stateless
  per-card check. This is the *measured* version of the E6 cross-release witness.
- The **constitutive ledger gate leaks 0/30** at a **30% release-suppression rate**.
  On this nested-filtering workload **every** suppressed release would itself reveal
  a small cell by differencing, so genuine collateral (suppressing a *safe,
  independent* release) is **0** here. Across τ the leakage stays 0 while coverage
  degrades gracefully (89%→55%).
- **Genuine collateral cost (independent re-analyses).** On a second workload of
  12×7 *independent* legitimate counts (no intended small cell), the same-scope
  guard suppresses **36/84 = 42.9%** by coincidence — the real privacy-utility cost
  of a guard that cannot tell a nested filter from an independent re-count. This
  motivates the scope-lattice composition (E10 / Proposition 2), which only compares
  *comparable* scopes and so avoids suppressing genuinely independent ones.
- **Naive per-count Laplace DP is a weak fit here**: at ε=1 the ±0.8 noise rarely
  changes a diff, so the attacker still recovers **21/30** exactly; ε=0.5 drops
  recovery to 14/30 but injects ±1.9 error into **every** released count. (This is
  the *uncomposed* DP regime; a budgeted/composed mechanism is future work.) Our
  gate keeps released counts **exact** and instead suppresses the unsafe ones.

## Honest scope
The guard (and this measurement) covers the **same-name, same-scope** integer/float
differencing channel. Cross-name relabel and scope omission remain (bounded by the
A1 single-egress + server-bound-scope assumption; see E6). A cross-goal disclosure
budget (formal DP composition) is future work; E8 shows why naive Laplace DP is not
a drop-in substitute for small-cell protection at usable utility.
