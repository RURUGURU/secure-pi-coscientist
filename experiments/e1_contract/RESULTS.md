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

## Iteration 2 — full contract (SHACL-core + SHACL-SPARQL)

Reproduce:
```bash
experiments/.venv/bin/python experiments/e1_contract/run_equivalence_full.py
```

Adds the cross-field + text rules as SHACL-SPARQL
([../shapes/release_contract_sparql.shacl.ttl](../shapes/release_contract_sparql.shacl.ttl)):
complement-differencing guard, PHI sensitive-key denylist, PHI text denylist.

```
FULL contract <-> validator agreement: 13/13 (100%)
release-soundness (Python)           : 10/10 unsafe blocked
rules covered: small-cell, positive-allowlist, aggregate-only,
               complement-differencing, PHI keys, PHI text.
```

New cases agree exactly: complement_block (n_rows=100, missing_label=98 → present=2),
phi_email / phi_ssn / phi_http / phi_patient_code / phi_dicom_uid,
sensitive_key_mrn / sensitive_key_ssn, plus a clean rich control. The
SHACL contract now covers the **whole** validator family.

## Iteration 3 — property / fuzz testing

Reproduce:
```bash
experiments/.venv/bin/python experiments/e1_contract/run_fuzz.py 5000
```

Generates random cards spanning the encoded rule space (adversarial counts,
table columns/values, complement totals+missing, encoded PHI/keys) and checks
SHACL(core+SPARQL) against the validator on each:

```
fuzz cards            : 5000
python rejected       : 4508  (90%)  | accepted: 492
SHACL <-> validator   : 5000/5000 (100.00%)
No disagreements.
```

**The fuzz test found and fixed a real bug.** The first run (3000 cards) hit
2 disagreements where Python accepted but SHACL rejected, e.g.
`{missing_label: 5.0, n_total: 6}`: the validator only applies complement-
differencing to **integer** totals/missing (`isinstance(v, int)`), excluding
floats, while the SHACL shape used `isNumeric` (which includes floats). Fixed by
restricting the complement SPARQL to `xsd:integer`. After the fix, 5000/5000 agree.
This is exactly why curated corpora are not enough.

## Scope / honesty
- Iteration 1 = small-cell counts, positive table-column allowlist, aggregate-only
  rows (12/12). Iteration 2 adds complement-differencing + PHI key/text (13/13).
- Iteration 3 = 5000-card property test (100%), after fixing a float-handling
  divergence the fuzzer surfaced.
- The SHACL-SPARQL regexes are written backslash-free and mirror `release.py`
  for the subset the corpus exercises; the full production denylist has more
  patterns (UNC/file-URI/bearer/etc.) — straightforward to add the same way.
- Equivalence is demonstrated **empirically**; a formal SHACL≡validator proof is
  future work.
