# E7 results — Per-rule ablation

Reproduce:
```bash
experiments/.venv/bin/python experiments/e7_ablation/run_ablation.py
```

Run on 2026-06-29 (modular SHACL contract; drop one rule group, re-validate):

```
card / rule                      none structural complement    phi-key   phi-text
---------------------------------------------------------------------------------
small_cell (structural)         block       LEAK      block      block      block
unexpected_column (structural)  block       LEAK      block      block      block
non_aggregate (structural)      block       LEAK      block      block      block
complement (complement)         block      block       LEAK      block      block
phi_key (phi-key)               block      block      block       LEAK      block
phi_text (phi-text)             block      block      block      block       LEAK
safe (None)                      pass       pass       pass       pass       pass
---------------------------------------------------------------------------------
unsafe cards leaked                 0          3          1          1          1
```

## Takeaway
The full contract leaks 0; removing any single rule group lets through exactly the
card(s) only that rule catches (a clean diagonal). So each rule contributes a
**distinct** safety guarantee -- there is no redundant rule, and none is doing all
the work. This complements E6 (what a malicious worker can still get past the
*whole* contract) by showing what each rule adds *within* it.

Ablation is done at the SHACL-shape level: the structural file
(small-cell + allowlist + aggregate-only) and the three SHACL-SPARQL shapes
(complement, PHI-key, PHI-text) are added/removed independently.
