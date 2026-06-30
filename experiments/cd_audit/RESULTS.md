# C/D results — Auditable certificate + coverage-vs-suppression

Reproduce:
```bash
experiments/.venv/bin/python experiments/cd_audit/run_audit.py
```

Run on 2026-06-29 (reuses production primitives `approval._stable_json` +
`_sha256_hex`, `data_common.safe_count_table`, `cards.validate_public_release`):

```
=== C: content-addressed evidence + tamper detection ===
offline replay (hash match + re-validate): 200/200
1-cell tamper caught by content hash      : 200/200
small-cell tamper caught by re-validation : 200/200

=== D: coverage-vs-suppression (all-or-nothing per table) ===
     N   P(min<5)   coverage   cell_cov
    20     98.75%      1.25%      0.60%
    50     97.25%      2.75%      1.81%
   100     91.50%      8.50%      7.46%
   200     78.50%     21.50%     21.05%
   500     66.50%     33.50%     33.25%
  1000     53.50%     46.50%     46.18%
  5000     23.75%     76.25%     76.29%
```

## C — content-addressed evidence (option C)
- **Offline replay 200/200:** a third party given only the public bundle
  recomputes each card's content hash AND re-runs the release validator → confirms
  "release-safe **AND** content-intact" with no access to the worker.
- **Tamper 200/200 (hash):** any single-cell change flips the sha256 content id.
- **Tamper 200/200 (re-validation):** a tamper that injects a small cell is *also*
  caught by re-running `validate_public_release` — defence in depth.
- The content hash is a portable "release-safe and grounded" **certificate**
  (reuses the exact production hashing of `approval.py`).

## D — coverage-vs-suppression curve (option D)
Because `safe_count_table` suppresses **every** exact group count when **any**
group is a small cell (to block complement/differencing reconstruction),
grounding coverage is **all-or-nothing per table** and therefore steeply
data-dependent: with a skewed 8-class distribution, a single rare class suppresses
the whole table. Coverage rises from **1.25% @ N=20** to **76% @ N=5000**.

**Poster artifact:** the coverage-vs-N (≡ coverage-vs-suppression-density) curve is
a new quantitative result — it shows the *price* the disclosure-control boundary
charges for grounding, and that the price falls as evidence volume grows. (To our
knowledge, prior provenance-coverage work \cite{aar-2026} does not measure
coverage under a disclosure-control boundary.)

## Honesty
- D's numbers depend on the synthetic class distribution (Dirichlet α=0.5, K=8);
  the *shape* (steep, all-or-nothing) is the contribution, not the exact %.
- C proves content integrity + release-safety of the *card*, not the factual
  correctness of its statistics.
