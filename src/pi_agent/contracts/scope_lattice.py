"""Cross-scope disclosure budget over a refinement lattice of analysis scopes.

The per-scope cross-release guard (store._ledger_disclosure_guards) blocks a small
difference between two totals released under the *same* scope string. A determined
worker can still difference two totals over *nested predicates* under different
scope labels (e.g. ``age>=50`` and ``age>=50 & dr>=2``), recovering the count of
the records the second predicate removes. This module closes that channel and, by
applying the guard over a single global log, bounds differencing leakage across any
number of goals (Theorem 1 in the paper).

A scope is an authoritative, server-bound predicate ``filter:<atom>&<atom>&...``
(conjunctive). Adding conjuncts shrinks the record set, so ``records(S) <= records(S')``
iff ``S`` carries at least the constraints of ``S'`` (atom-superset). Two scopes are
*comparable* iff their atom sets are nested; only comparable totals can difference to
a single record-subset count, so the budget compares exactly those.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Optional


def parse_scope(scope: object) -> Optional[frozenset]:
    """``filter:age>=50&dr>=2`` -> frozenset of atoms; non-predicate scope -> None."""
    if not isinstance(scope, str) or not scope.startswith("filter:"):
        return None
    body = scope[len("filter:"):].strip()
    if not body:
        return frozenset()
    return frozenset(a.strip() for a in body.split("&") if a.strip())


def refines(a: frozenset, b: frozenset) -> bool:
    """True iff records(a) subset-of records(b): a has at least b's constraints."""
    return b <= a


def comparable(a: frozenset, b: frozenset) -> bool:
    return refines(a, b) or refines(b, a)


class CrossScopeBudget:
    """Lattice guard: a released total may not differ by a protected small cell from
    any prior released total over a *comparable* scope. Optionally persisted so the
    invariant composes across goals/processes sharing one log."""

    def __init__(self, tau: int, path: Optional[Path] = None) -> None:
        self.tau = int(tau)
        self.path = Path(path) if path is not None else None
        self.entries: list[tuple[frozenset, float]] = []
        if self.path is not None and self.path.exists():
            for atoms, total in json.loads(self.path.read_text()):
                self.entries.append((frozenset(atoms), float(total)))

    def _save(self) -> None:
        if self.path is not None:
            self.path.write_text(json.dumps([[sorted(a), t] for a, t in self.entries]))

    def admits(self, atoms: frozenset, total: float) -> bool:
        """Would releasing `total` over `atoms` keep every comparable pair >= tau?"""
        for prior_atoms, prior_total in self.entries:
            if comparable(atoms, prior_atoms) and 0 < abs(total - prior_total) < self.tau:
                return False
        return True

    def record(self, atoms: frozenset, total: float) -> None:
        self.entries.append((frozenset(atoms), float(total)))
        self._save()

    def check_and_record(self, atoms: frozenset, total: float) -> bool:
        """Admit (and record) iff it preserves the >=tau invariant on comparable pairs."""
        if not self.admits(atoms, total):
            return False
        self.record(atoms, total)
        return True
