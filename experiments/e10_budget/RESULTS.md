# E10 results — Cross-scope disclosure budget (Proposition 2)

Reproduce:
```bash
experiments/.venv/bin/python experiments/e10_budget/run_budget.py
```
Unit tests:
```bash
PYTHONPATH=src:tests python3 -m unittest tests.test_scope_lattice -v
```

Drives the real `GoalStore` with a shared `scope_lattice.CrossScopeBudget` across two
goals. Comparability is decided **semantically** (`age>=60` refines `age>=50`), not by
lexical atom-subset. τ=5.

Run on 2026-06-29:

```
guard                                        cross-goal leak   collateral
per-scope guard (same-goal, exact scope)                 5/5          0/5
naive global guard (any prior total)                     0/5          5/5
refinement-lattice budget (ours)                         0/5          0/5

Prop.2 (lattice, pairwise comparable): cells < tau recoverable : 0 -> HOLDS

Boundary probes (what the bound does and does NOT cover):
  (1) range refinement age>=50 vs age>=60 (diff 2): BLOCKED (semantic refines)
  (2) inclusion-exclusion over 4/4 admitted scopes recovers a cell of 3 (< tau):
      NOT bounded (needs a DP budget -- future work)
```

## What this shows
- **per-scope guard** (same-goal, exact scope) misses **5/5** cross-goal nested cells.
- **naive global guard** catches them but over-suppresses **5/5** independent
  incomparable re-analyses (the 42.9% collateral of E8, in microcosm).
- The **refinement-lattice budget** is the only one with both **0/5 leakage** and
  **0/5 collateral**; it composes across goals via the single shared log
  (**Proposition 2**).

## Honest boundary (this is the corrected, scoped claim)
The adversarial review found the original "Theorem 1" over-claimed; Prop. 2 is the
honest, code-backed statement (a *single comparable pair* bound, immediate by
construction), with two measured boundary probes:
- **(1) Range fidelity — fixed in code.** A lexical atom-subset test would miss
  `age>=50` vs `age>=60` (records nested, atom-sets not). The **semantic refinement**
  (`_atom_implies`) blocks it; pinned by `tests/test_scope_lattice.py`.
- **(2) Multi-release inclusion–exclusion — out of scope.** From `age>=50`=303,
  `age>=50&dr>=2`=103, `age>=50&site=A`=103, and the complement=100 (all admitted —
  the only within-τ differences are between *incomparable* scopes), an attacker
  recovers `|dr>=2 ∧ site=A| = 103+103−(303−100) = 3 < τ` **exactly**. Bounding
  arbitrary linear combinations over the lattice is the differential-privacy problem;
  a formal DP budget is future work.
- **Composition** requires a single shared serialized log (one writer or external
  locking); `check_and_record` re-reads the log before checking. Opt-in
  (`GoalStore(root, cross_scope_budget=...)`, default off; no regression).
