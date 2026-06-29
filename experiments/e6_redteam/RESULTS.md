# E6 results — Red-team sweep: which covert-channel axes the ledger closes

Reproduce:
```bash
experiments/.venv/bin/python experiments/e6_redteam/run_redteam.py
```
Unit tests for the same guards:
```bash
PYTHONPATH=src:tests python3 -m unittest tests.test_ledger_guards -v
```

Run on 2026-06-29:

```
variant                                                                           result    verdict
(b1) card metric mantissa (auc 10dp)                                              BLOCKED   closed
(b2) REPORT section mantissa (auc 10dp)                                           BLOCKED   closed
(c1) cross-release int totals 100->97 (same scope)                                BLOCKED   closed
(c2) cross-release FLOAT totals 100.0->97.0 (same scope)                          BLOCKED   closed
(c3) cross-NAME relabel n_rows=100 then n_total=97 [residual]                     accepted  residual
(c4) scope omitted (empty) 100 then 97 [residual: needs A1+scope-binding]         accepted  residual
(a) identifier in allowlisted categorical [residual: needs per-column allowlist]  accepted  residual

ledger gate CLOSES 4 variants (card+report mantissa, int+float cross-release).
```

## What this shows
A **stateless per-card contract** cannot see the mantissa or cross-release
channels. The **append-only ledger gate** can: the constitutive store gate
(`store._ledger_disclosure_guards`) runs the per-card contract AND two
ledger-level guards. We sweep **orthogonal variants** of each channel so the
"closed" claim reflects coverage, not a single witness:

- **(b) mantissa quantization** — no public numeric value may carry an
  attacker-controlled high-precision payload (max 6 decimals). Closed on **both**
  a `DataAnalysisCard` metric/table **and** a `PublicReportCard` section (b1, b2).
- **(c) cross-release differencing** — within one explicit `analysis_scope`, a
  newly released total must not differ from a prior released total of the same
  name by a protected small cell. Closed for **integer and float** totals (c1,
  c2). This is only possible because the append-only ledger retains prior
  releases; it is a cross-release lift of the pre-existing intra-card
  complement-differencing guard.

## Honest residuals
- **(c3) cross-name relabel** (`n_rows` then `n_total`) and **(c4) scope
  omission/relabel** evade the cross-release guard. They are bounded by the **A1
  single-egress + server-bound-scope** assumption: a worker that relabels or
  omits the scope is the same off-channel worker A1 already excludes.
- **(a) categorical-identifier channel**: a short allowlisted value (e.g. an
  11-char MRN) is content-indistinguishable from a legitimate label; closing it
  needs a **per-column value allowlist** (deployment policy), not a general rule.
- **Coverage cost**: the cross-release guard also rejects a *legitimate*
  same-scope re-analysis whose total moves by 1–4 (exact re-runs and moves ≥ τ
  pass). Both behaviors are pinned by `tests/test_ledger_guards.py`.

## Scope of the guarantee
The ledger-level guards live at the store gate (exercised by this sweep and by
`tests/test_ledger_guards.py`); they are **not** part of the SHACL contract a
third party re-validates (E1) — cross-release is structurally impossible for a
stateless per-card shape. A cross-goal disclosure budget (differential privacy)
is future work.
