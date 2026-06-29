"""E2 baseline -- closed-world reference resolution vs an OWL-DL reasoner (FAIR).

An earlier version cold-started a HermiT JVM and classified a degenerate taxonomy
per call (so ~250 ms was process startup, not reasoning) and timed the
closed-world side on a 3-element literal. This version is fair:

  * The OWL-DL side uses a real TBox (Evidence; Released/NonReleased subclasses;
    Released disjointWith NonReleased) over N individuals, and we DECOMPOSE the
    cost into a one-time JVM/startup floor (measured on a 2-individual ontology)
    and the marginal classification cost (total - floor).
  * The closed-world side resolves 3 cited refs against an N-sized released set
    (a realistic dict-of-ids membership, the operation the store performs).

We report all three so the reader can see exactly what is process startup vs
reasoning vs set membership -- not a single rigged ratio.

Run:
    experiments/.venv/bin/python experiments/e2_admissibility/run_dl_baseline.py
"""

from __future__ import annotations

import time

import owlready2

owlready2.JAVA_EXE = "/opt/homebrew/opt/openjdk/bin/java"


def closed_world_us(n: int, iters: int = 20000) -> float:
    released = {f"card_{i}" for i in range(n)}
    cited = [f"card_{i}" for i in range(min(3, n))]
    t0 = time.perf_counter()
    for _ in range(iters):
        all(r in released for r in cited)
    return (time.perf_counter() - t0) / iters * 1e6


def dl_total_ms(n: int) -> float:
    onto = owlready2.get_ontology(f"http://secure-pi.example/o{n}_{time.perf_counter_ns()}.owl")
    with onto:
        class Evidence(owlready2.Thing):
            pass

        class Released(Evidence):
            pass

        class NonReleased(Evidence):
            pass

        owlready2.AllDisjoint([Released, NonReleased])
    for i in range(n):
        Released(f"card_{i}", namespace=onto)
    NonReleased("query_unreleased", namespace=onto)
    t0 = time.perf_counter()
    with onto:
        owlready2.sync_reasoner(onto, debug=0)  # HermiT (new JVM each call in owlready2)
    return (time.perf_counter() - t0) * 1e3


def main() -> int:
    # one-time floor: JVM startup + trivial classify (2 individuals), best of 3
    floor = min(dl_total_ms(2) for _ in range(3))
    print("=== E2 baseline: closed-world membership vs OWL-DL reasoner (HermiT) ===")
    print(f"JVM startup floor (2-indiv ontology, best of 3): {floor:.0f} ms\n")
    print(f"{'n':>6}  {'closed_world_us':>15}  {'DL_total_ms':>11}  {'DL_marginal_ms':>14}")
    print("-" * 54)
    for n in (10, 100, 1000, 5000):
        cw = closed_world_us(n)
        total = min(dl_total_ms(n) for _ in range(3))  # best-of-3 (stable lower bound)
        marginal = max(0.0, total - floor)
        print(f"{n:>6}  {cw:>15.3f}  {total:>11.0f}  {marginal:>14.0f}")
    print("-" * 54)
    print("Reading: an OWL-DL reasoner call is dominated by JVM/process startup")
    print("(~floor ms) even before classification; closed-world admissibility is a")
    print("sub-microsecond set-membership check that avoids invoking a DL reasoner")
    print("per output at all -- the cost ontoconstrained-2026 cites for leaving its")
    print("DL verifier unimplemented. The honest claim is decidability + no per-output")
    print("reasoner call, not a single headline speedup ratio.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
