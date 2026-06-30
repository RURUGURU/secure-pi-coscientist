"""Cross-scope disclosure budget over a refinement lattice of analysis scopes.

The per-scope cross-release guard (store._ledger_disclosure_guards) blocks a small
difference between two totals released under the *same* scope string. A determined
worker can still difference two totals over *nested predicates* under different
scope labels (e.g. ``age>=50`` and ``age>=50 & dr>=2``), recovering the count of
the records the second predicate removes. This module closes that channel and, by
applying the guard over a single global log, bounds differencing leakage across any
number of goals (Proposition 2 in the paper).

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


_OPS = (">=", "<=", ">", "<", "=")  # order matters: match >=/<= before >/<


def parse_scope(scope: object) -> Optional[frozenset]:
    """``filter:age>=50&dr>=2`` -> frozenset of atoms; non-predicate scope -> None."""
    if not isinstance(scope, str) or not scope.startswith("filter:"):
        return None
    body = scope[len("filter:"):].strip()
    if not body:
        return frozenset()
    return frozenset(a.strip() for a in body.split("&") if a.strip())


def _parse_atom(atom: str):
    """(var, op, value) for an ordered/equality atom; (atom, None, None) for a flag."""
    for op in _OPS:
        if op in atom:
            var, _, val = atom.partition(op)
            val = val.strip()
            try:
                return var.strip(), op, float(val)
            except ValueError:
                return var.strip(), op, val
    return atom.strip(), None, None


def _atom_implies(a, b) -> bool:
    """records satisfying atom a subset-of records satisfying atom b (same var).

    Semantic, not lexical: ``age>=60`` implies ``age>=50``. Handles equality and
    numeric thresholds; for anything it cannot reason about it falls back to exact
    equality (sound: never claims an unproven implication)."""
    va, oa, xa = a
    vb, ob, xb = b
    if va != vb:
        return False
    if oa is None or ob is None:
        return a == b
    if ob == "=":                      # b is a single point
        return oa == "=" and xa == xb
    if not isinstance(xb, (int, float)):
        return a == b
    lower, upper = {">=", ">"}, {"<=", "<"}
    if oa == "=":                      # a is a point: is it inside b's half-line?
        if not isinstance(xa, (int, float)):
            return a == b
        return (xa >= xb if ob == ">=" else xa > xb) if ob in lower else (
            xa <= xb if ob == "<=" else xa < xb)
    if not isinstance(xa, (int, float)):
        return a == b
    if oa in lower and ob in lower:    # both lower bounds: a subset b iff a starts no lower than b
        if xa > xb:
            return True
        if xa < xb:
            return False
        return not (oa == ">=" and ob == ">")   # equal bound: a incl => b must incl
    if oa in upper and ob in upper:
        if xa < xb:
            return True
        if xa > xb:
            return False
        return not (oa == "<=" and ob == "<")
    return False                       # opposite directions: not a subset


def refines(a: frozenset, b: frozenset) -> bool:
    """True iff records(a) subset-of records(b): every constraint of b is implied by
    some constraint of a (a may carry extra conjuncts, which only shrink the set)."""
    pa = [_parse_atom(x) for x in a]
    return all(any(_atom_implies(x, y) for x in pa) for y in (_parse_atom(z) for z in b))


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

    def _reload(self) -> None:
        if self.path is not None and self.path.exists():
            self.entries = [(frozenset(a), float(t)) for a, t in json.loads(self.path.read_text())]

    def check_and_record(self, atoms: frozenset, total: float) -> bool:
        """Admit (and record) iff it preserves the >=tau invariant on comparable pairs.

        Composition across goals/processes requires a single shared, serialized log:
        we re-read the persisted log before checking so a shared single-writer path
        sees prior goals' releases. Concurrent multi-writer use still needs external
        locking (the store provides an flock); see the paper's composition caveat."""
        self._reload()
        if not self.admits(atoms, total):
            return False
        self.record(atoms, total)
        return True
