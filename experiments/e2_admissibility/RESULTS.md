# E2 results — Closed-world grounding admissibility (real GoalStore)

Reproduce:
```bash
experiments/.venv/bin/python experiments/e2_admissibility/run_admissibility.py
```

Run on 2026-06-29 (drives `GoalStore._released_evidence_refs` directly):

```
=== E2: closed-world admissibility ===
admit/withhold accuracy          : 6/6 (100%)
ungrounded reaching the coordinator (gate OFF): 3
ungrounded reaching the coordinator (gate ON) : 0  (target 0)
randomized admissibility fuzz   : 4000/4000 (100%) match ground truth
depth-invariance (D=2,5,10,20,40): 2/2 (100%) at every depth  <-- accuracy flat in workflow depth

=== latency vs released-set size (mean over 200 checks, 3 refs) ===
 n_events   admit_us  withhold_us
       10     2137.8       2068.6
       50    10054.6       9997.5
      100    19764.0      19943.9
      200    39560.9      39868.2
      500    99100.4      99170.8

closed-world reference resolution: sound, terminating, no DL reasoner.
```

## Takeaways for the poster
- **Soundness (the headline):** every cited evidence ref must resolve into the
  released public-event set, else `insufficient_evidence`. Invented references are
  withheld with **0** ungrounded claims reaching the coordinator (gate ON), vs all 3 reaching
  the coordinator with the gate OFF. Admit/withhold accuracy **6/6**.
- **Linear & reasoner-free:** latency grows **linearly** with the released-set
  size (~0.2 ms/event: 2 ms @ 10 events → 99 ms @ 500). The cost is re-reading the
  append-only JSONL ledger each call (trivially cacheable to O(1)); crucially it is
  `O(events × refs)` set membership with **no OWL-DL reasoner** — the per-output DL
  entailment that prior work \cite{ontoconstrained-2026} leaves *unimplemented*
  because of reasoner latency.
- **Why it is sound:** the coordinator/worker privacy boundary makes the released set the
  *complete, authoritative* universe, so a closed-world assumption is justified
  here (unlike open-world KGs).

## DL-reasoner baseline (fair, decomposed)

Reproduce (needs Java; openjdk + owlready2 installed):
```bash
experiments/.venv/bin/python experiments/e2_admissibility/run_dl_baseline.py
```

```
JVM startup floor (2-indiv ontology, best of 3): 214 ms

     n  closed_world_us  DL_total_ms  DL_marginal_ms   (best-of-3; machine-dependent)
    10            0.274          218               5
   100            0.269          246              33
  1000            0.281          340             126
  5000            0.283          722             508
```
(Absolute DL times vary run-to-run by machine load; floor and per-n totals are
best-of-3. The robust facts are: closed-world is sub-microsecond and flat; a DL
call costs a couple hundred ms startup plus classification growing into the
hundreds of ms at thousands of nodes.)

We **decompose** the OWL-DL cost rather than report a single ratio: a HermiT call
(via owlready2, real TBox with `Released`/`NonReleased` disjointness) costs a
fixed **~214 ms JVM/process-startup floor** plus **classification that grows with
the ontology** (in this best-of-3 run, marginal 5 → 508 ms as individuals go
10 → 5000; total 218 → 722 ms). The
closed-world admissibility decision is a **~0.3 µs** set-membership check, flat
in |R|. The honest claim is *decidability + no per-output DL reasoner call* (the
cost \cite{ontoconstrained-2026} cites for leaving its verifier unimplemented) —
**not** a headline speedup ratio. The earlier version of this script cold-started
the JVM per call against a degenerate taxonomy and timed a 3-element literal; this
version is fair (decomposed startup vs classification; realistic membership).

## Honesty
- The guarantee is *reference* grounding (the cited card/event exists in the
  released set), not the factual correctness of that card's statistics.
- The DL baseline times HermiT classifying an ontology of released individuals;
  it is a proxy for the per-query reasoning a DL-based gate would pay, dominated
  by JVM startup + classification.
- Latency is wall-clock on this machine, single-process; it measures the real
  store path (disk read + JSON parse), not an isolated micro-benchmark.
