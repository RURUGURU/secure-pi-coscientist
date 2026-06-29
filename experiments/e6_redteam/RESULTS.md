# E6 results — Red team, and how the ledger closes covert channels

Reproduce:
```bash
experiments/.venv/bin/python experiments/e6_redteam/run_redteam.py
```

Run on 2026-06-29:

```
(1) per-card contract alone (stateless) -- cannot see (b) or (c):
  (a) identifier in allowlisted categorical : pass
  (b) high-precision metric mantissa        : pass
  (c) each card alone (100, then 97)        : pass

(2) constitutive LEDGER gate (per-card contract + ledger guards):
  (a) identifier in allowlisted categorical : ACCEPTED -> residual (needs per-column allowlist)
  (b) high-precision metric mantissa        : BLOCKED by ledger gate
  (c) cross-release (100 then 97)           : BLOCKED by ledger gate

 contrast -- accidental PHI the gate blocks at the ledger:
   MRN keyword / small cell / free-text column: blocked OK

ledger gate closes 2/2 channels a stateless validator misses (mantissa + cross-release).
```

## What changed (strengthening)
Earlier, all three covert channels of an actively-malicious PC2 passed. We added
two **ledger-level disclosure guards** at the constitutive store gate
(`store._ledger_disclosure_guards`), which the append-only ledger makes possible
and a stateless per-card validator cannot:
- **(b) mantissa quantization** — a public numeric metric may not carry an
  attacker-controlled high-precision payload (max 6 decimals). Now BLOCKED.
- **(c) cross-release differencing** — within one explicit `analysis_scope`, a
  newly released total must not differ from a prior released total by a protected
  small cell (the complement would be a small cell). Now BLOCKED. This is only
  possible because the ledger retains prior releases.

So the guarantee now extends beyond an honest-but-buggy worker to **two of the
three** covert channels of a malicious worker.

## Honest residual
**(a) the categorical-identifier channel** still passes: a short allowlisted
categorical value (e.g. an 11-char MRN) is indistinguishable from a legitimate
label by content alone. Closing it needs a **per-column value allowlist** (a
deployment policy), not a general rule; we state this as the remaining scope. The
cross-release guard is also per-`analysis_scope` and intra-goal; a cross-goal or
cross-scope disclosure budget (differential privacy) is future work.
