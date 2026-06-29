# E10 results — Cross-scope disclosure-budget composition (Theorem 1)

Reproduce:
```bash
experiments/.venv/bin/python experiments/e10_budget/run_budget.py
```
Unit tests:
```bash
PYTHONPATH=src:tests python3 -m unittest tests.test_scope_lattice -v
```

Drives the real `GoalStore` with a shared `scope_lattice.CrossScopeBudget` across two
goals. Workload: 5 **cross-goal** nested-predicate small cells (parent in goal A,
child in goal B; e.g. `filter:age>=50` n=200 and `filter:age>=50&dr>=2` n=197 → cell
3) + 5 **independent incomparable** re-analyses with coincidental within-τ totals
(`filter:site=A` 120 vs `filter:site=B` 118). τ=5.

Run on 2026-06-29:

```
guard                                        cross-goal leak   collateral
per-scope guard (same-goal, exact scope)                 5/5          0/5
naive global guard (any prior total)                     0/5          5/5
refinement-lattice budget (ours)                         0/5          0/5

Theorem 1 (lattice): recoverable comparable-pair cells < tau : 0 -> HOLDS
```

## What this shows
- The **per-scope guard** (same-goal, exact scope string) misses **5/5** cross-goal
  nested cells — different goals and different scope labels — so it leaks.
- A **naive global guard** (block any prior total within τ) catches them but
  over-suppresses **5/5** independent incomparable re-analyses (the 42.9% collateral
  of E8, in microcosm).
- The **refinement-lattice budget** compares only **comparable** (nested) scopes over
  a single global log, so it leaks **0/5** *and* has **0/5** collateral — the only
  guard achieving both. Because the invariant is maintained over the union of all
  goals' releases, the bound **composes across goals** (Theorem 1).
- **Theorem 1 holds empirically**: under the lattice budget, no comparable-pair
  difference smaller than τ is recoverable.

## Scope / honesty
The lattice needs **server-bound, predicate-structured scopes** (`filter:atom&atom`);
opaque scope strings fall back to the per-scope guard. Comparability is decided by
atom-set nesting (a conjunctive fragment); richer predicate languages (ranges,
disjunction) would need a fuller refinement test. Incomparable predicates can still
*coincidentally* share a difference value, but it is not attributable to a single
record subset, so it is not a reconstruction (see Theorem 1 remark). The budget is
opt-in (`GoalStore(root, cross_scope_budget=...)`, default off) to preserve existing
behavior; cross-goal composition with a *formal* DP budget remains future work.
