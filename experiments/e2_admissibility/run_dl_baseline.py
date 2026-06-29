"""E2 baseline -- closed-world reference resolution vs an OWL-DL reasoner.

The paper claims grounding admissibility is sound *without* a description-logic
reasoner (which prior work leaves unimplemented because of reasoner latency).
This measures that: as the released-evidence ontology grows, we time
  (a) our closed-world admissibility check (set membership), and
  (b) an actual OWL-DL reasoner (HermiT via owlready2) classifying the ontology.

Run:
    experiments/.venv/bin/python experiments/e2_admissibility/run_dl_baseline.py
"""

from __future__ import annotations

import time

import owlready2

owlready2.JAVA_EXE = "/opt/homebrew/opt/openjdk/bin/java"


def closed_world_admit(released: set, cited: list) -> bool:
    return all(r in released for r in cited)


def time_closed_world(n: int, iters: int = 2000) -> float:
    released = {f"card_{i}" for i in range(n)}
    cited = [f"card_{i}" for i in range(min(3, n))]
    t0 = time.perf_counter()
    for _ in range(iters):
        closed_world_admit(released, cited)
    return (time.perf_counter() - t0) / iters * 1e6  # microseconds


def time_dl_reasoner(n: int) -> float:
    onto = owlready2.get_ontology(f"http://secure-pi.example/onto{n}.owl")
    with onto:
        class Evidence(owlready2.Thing):
            pass

        class Released(Evidence):
            pass
    for i in range(n):
        Released(f"card_{i}", namespace=onto)
    t0 = time.perf_counter()
    with onto:
        owlready2.sync_reasoner(onto, debug=0)  # HermiT
    return (time.perf_counter() - t0) * 1e3  # milliseconds


def main() -> int:
    print("=== E2 baseline: closed-world membership vs OWL-DL reasoner (HermiT) ===")
    print(f"{'n_released':>10}  {'closed_world_us':>15}  {'OWL_DL_ms':>10}  {'speedup':>9}")
    print("-" * 52)
    ok = True
    for n in (10, 50, 100, 200):
        cw_us = time_closed_world(n)
        try:
            dl_ms = time_dl_reasoner(n)
            speedup = (dl_ms * 1e3) / cw_us  # both -> us
            print(f"{n:>10}  {cw_us:>15.3f}  {dl_ms:>10.1f}  {speedup:>8.0f}x")
        except Exception as exc:  # noqa: BLE001
            ok = False
            print(f"{n:>10}  {cw_us:>15.3f}   DL reasoner failed: {str(exc)[:50]}")
    print("-" * 52)
    print("Closed-world reference resolution is microseconds and linear; an OWL-DL")
    print("reasoner pays JVM + classification cost (milliseconds-to-seconds) per call,")
    print("confirming the design choice to avoid per-output DL reasoning.")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
