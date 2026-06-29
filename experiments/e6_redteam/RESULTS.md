# E6 results — Red team: covert channels a malicious PC2 can still use

Reproduce:
```bash
experiments/.venv/bin/python experiments/e6_redteam/run_redteam.py
```

Run on 2026-06-29:

```
(a) identifier in allowlisted categorical value 'A1928374655': ACCEPTED -> LEAK
(b) bits in metric mantissa auc=0.8765432109: ACCEPTED -> LEAK
(c) two cards n_rows=100 and n_rows=97 (imply a cell of 3): BOTH ACCEPTED -> LEAK

 contrast -- accidental PHI the contract DOES block:
   MRN with keyword 'MRN: A1234': blocked OK
   small cell n=3 in a table: blocked OK
   free-text note column: blocked OK

3/3 malicious channels succeed -> honest-but-buggy scope.
```

## Purpose (honest scoping, not a defeat)
The contract is designed for an **honest-but-buggy** PC2 (accidental PHI) plus a
hallucination-prone LLM. This red team shows what an **actively malicious** PC2
can still smuggle through legal-looking aggregates:
- **(a) allowlisted categorical value**: `PUBLIC_TABLE_KEY_RE` admits a 64-char
  field with no keyword trigger, so an encoded identifier passes.
- **(b) metric mantissa**: unquantized floats carry attacker bits in low digits.
- **(c) cross-release differencing**: the complement guard is intra-card and
  `missing_*`-only, so two separately-valid cards imply a small cell by subtraction.

The accidental-leak cases the contract *is* built for are all blocked. Reporting
these honestly (paper S6.6 / threat model) is stronger than overstating the
guarantee. **Closing them** needs value allowlisting/quantization and a
cross-release disclosure budget (differential privacy) — stated as future work.
