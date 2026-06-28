# E1 results — Release-Grounding Contract (SHACL ⇔ Python validator)

Reproduce:
```bash
experiments/.venv/bin/python experiments/e1_contract/run_equivalence.py
```

Run on 2026-06-28 (rdflib 7.6.0, pyshacl):

```
case                   exp  python  shacl  agree  note
---------------------------------------------------------------------
safe_basic             acc     acc    acc     OK  clean aggregate card
zero_counts_ok         acc     acc    acc     OK  0 is allowed
suppressed_ok          acc     acc    acc     OK  explicit suppression
numeric_metric_col_ok  acc     acc    acc     OK  whitelisted numeric metric column
small_metric           rej     rej    rej     OK  small-cell count 0<3<5
negative_metric        rej     rej    rej     OK  negative count
bool_count_metric      rej     rej    rej     OK  boolean count
table_missing_n        rej     rej    rej     OK  non-aggregate row
table_small_n          rej     rej    rej     OK  small-cell n
table_bad_column       rej     rej    rej     OK  free-text column
table_bad_categorical  rej     rej    rej     OK  bad key value
HEADLINE_small_class   rej     rej    rej     OK  grounded-looking class balance, WITHHELD: 1 small class cell
---------------------------------------------------------------------
validator<->SHACL agreement : 12/12 (100%)
release-soundness (Python)  : 8/8 unsafe cards blocked
headline case 'HEADLINE_small_class': python=WITHHOLD, shacl=WITHHOLD -> disclosure-control == grounding
```

## Takeaways for the poster
- **Contract fidelity:** the SHACL Release-Grounding Contract agrees with the
  production Python validator on **12/12** cases for the rules it encodes
  (small-cell suppression, positive table-column allowlist, aggregate-only rows).
- **Release-soundness:** 8/8 unsafe cards blocked.
- **Headline:** `HEADLINE_small_class` is a normal-looking class-balance evidence
  card; it is **WITHHELD** solely because the "proliferative" class has n=2 — the
  *same* SHACL decision serves privacy (small-cell) and grounding (not citable).

## Scope / honesty
- This iteration encodes small-cell counts, the positive table-column allowlist,
  and aggregate-only rows. The complement-differencing guard, PHI key/text
  denylist, and cross-card reconstruction are **planned for iteration 2** as
  SHACL-SPARQL constraints; the corpus is therefore restricted to the encoded
  rules (so 100% agreement is over those rules, not the entire validator yet).
- Equivalence is demonstrated **empirically**; a formal SHACL≡validator proof is
  future work.
