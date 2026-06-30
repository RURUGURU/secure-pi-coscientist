# E9 results — Baseline comparator: what the release-is-cite coupling buys

Reproduce:
```bash
experiments/.venv/bin/python experiments/e9_baseline/run_baseline.py
```

The contribution is the **coupling** of disclosure control and citation grounding:
release-admissibility is constitutive AND the released set is the closed world a
model may cite. A **decoupled** system (disclosure gate + a separate grounding
check) can admit a citation to a card disclosure **rejected** — the worker saw the
private card, cited its id, and the grounding check trusts the worker's local card
store. We measure this over the same workload, driving the **real `GoalStore`** for
the released set.

Run on 2026-06-29:

```
workload: 14 safe + 6 disclosure-rejected cards produced; 14 released.
report cites 24 ids: 14 grounded + 6 rejected-card + 4 fabricated = 10 ungrounded.

config                                         ungrounded cites admitted
per-card + naive grounding (decoupled)                              6/10
constitutive ledger gate (ours)                                     0/10
```

## What this shows
- A **decoupled** baseline admits **6/10** ungrounded citations — *every* citation
  to a disclosure-rejected card — because its grounding check answers "did the
  worker produce this card?" not "was it released?".
- Because **release is cite**, our constitutive gate admits **0/10**: a rejected
  card is absent from the released ledger, so its citation raises
  `insufficient_evidence`. Both configs reject the 4 fabricated ids; the **coupling**
  is what additionally blocks the 6 rejected-but-real cards.

This is the citation-soundness axis; E8 is the disclosure-leakage axis. Together
they show the two risks the paper unifies are each handled, and that decoupling
them re-opens the rejected-card citation channel.

## Honest scope
"Ungrounded" here means **reference grounding** — the cited id does not dereference
to a released public node — not factual accuracy of the statistics or faithfulness
of prose (see paper limitations). The baseline is a faithful stand-in for a
grounding checker that lacks the constitutive coupling; we do not claim it is the
only possible decoupled design.
