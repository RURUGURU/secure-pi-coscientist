# E2 results — Closed-world grounding admissibility (real GoalStore)

Reproduce:
```bash
experiments/.venv/bin/python experiments/e2_admissibility/run_admissibility.py
```

Run on 2026-06-29 (drives `GoalStore._released_evidence_refs` directly):

```
=== E2: closed-world admissibility ===
admit/withhold accuracy          : 6/6 (100%)
ungrounded reaching PC1 (gate OFF): 3
ungrounded reaching PC1 (gate ON) : 0  (target 0)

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
  withheld with **0** ungrounded claims reaching PC1 (gate ON), vs all 3 reaching
  PC1 with the gate OFF. Admit/withhold accuracy **6/6**.
- **Linear & reasoner-free:** latency grows **linearly** with the released-set
  size (~0.2 ms/event: 2 ms @ 10 events → 99 ms @ 500). The cost is re-reading the
  append-only JSONL ledger each call (trivially cacheable to O(1)); crucially it is
  `O(events × refs)` set membership with **no OWL-DL reasoner** — the per-output DL
  entailment that prior work \cite{ontoconstrained-2026} leaves *unimplemented*
  because of reasoner latency.
- **Why it is sound:** the PC1/PC2 privacy boundary makes the released set the
  *complete, authoritative* universe, so a closed-world assumption is justified
  here (unlike open-world KGs).

## DL-reasoner baseline (measured)

Reproduce (needs Java; openjdk + owlready2 installed):
```bash
experiments/.venv/bin/python experiments/e2_admissibility/run_dl_baseline.py
```

```
n_released  closed_world_us   OWL_DL_ms    speedup
        10            0.354       331.5    935270x
        50            0.344       234.5    681758x
       100            0.330       250.7    760609x
       200            0.327       257.9    788727x
```

Closed-world reference resolution is **~0.33 microseconds** and flat; an actual
OWL-DL reasoner (**HermiT** via owlready2) pays **~250 ms** per call (JVM +
classification). That is a **~10^5--10^6x** difference, empirically confirming
the design choice to avoid per-output DL reasoning -- the exact bottleneck prior
work \cite{ontoconstrained-2026} cites for leaving its DL verifier unimplemented.
(The store-path numbers above include disk I/O; this micro-benchmark isolates the
admissibility decision itself.)

## Honesty
- The guarantee is *reference* grounding (the cited card/event exists in the
  released set), not the factual correctness of that card's statistics.
- The DL baseline times HermiT classifying an ontology of released individuals;
  it is a proxy for the per-query reasoning a DL-based gate would pay, dominated
  by JVM startup + classification.
- Latency is wall-clock on this machine, single-process; it measures the real
  store path (disk read + JSON parse), not an isolated micro-benchmark.
