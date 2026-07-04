# Experiments — Releasable Is Citable

These experiments produce the paper's evidence. They are grounded in the **real**
coordinator/worker release validator (`src/pi_agent/contracts/`) and the open or
synthetic datasets used by the paper.

## Setup

```bash
python3 -m venv experiments/.venv
experiments/.venv/bin/pip install -r experiments/requirements.txt
python3 data/download_all.py     # if you have not already
```

The main `pi_agent` package stays **stdlib-only**; all third-party deps
(rdflib, pyshacl, pyarrow) are confined to `experiments/.venv`.

## The experiments in the paper (E1, E2, E3, E5, E6, E7, E8, E9, E10, E11, C/D)

> Authoritative status + numbers are in the **Results** table below and each
> experiment's `RESULTS.md`. Sketches:

### E1 — The Release-Grounding Contract is sound (`e1_contract/`)
**Claim:** the disclosure-control gate and the LLM grounding gate are *one* SHACL
contract — a card is `release-admissible` **iff** it is `citable`.
- `shapes/release_contract.shacl.ttl` — SHACL shapes encoding the validator rules
  (small-cell suppression `n>=5`, positive table-column allowlist, complement-
  differencing guard, PHI key/text denylist).
- `e1_contract/run_equivalence.py` — feed a corpus of safe + deliberately-unsafe
  cards through **both** the Python validator (`cards.validate_public_release`)
  and the SHACL shapes; report agreement (target: identical accept/reject).
- **Metrics:** release-soundness (% unsafe blocked, target 100%), validator↔SHACL
  agreement, leakage-blocked-rate, ungrounded-claim-reaches-coordinator (target 0).

### E2 — Closed-world grounding admissibility (`e2_admissibility/`)
**Claim:** because the privacy boundary makes the released set the *complete*
universe, `claim admissible ⇔ every cited term resolves into ReleasedRefs` is a
**sound, terminating, O(claims×refs)** check — no OWL-DL reasoning needed.
- Reuses `store._released_evidence_refs` semantics; instruments admit/withhold.
- **Metrics:** grounding-completeness, admit/withhold accuracy vs ground truth,
  per-payload latency vs an (optional) HermiT/ELK DL baseline as ontology size grows.

### E3 — Bounding the guarantee (`e3_hallucination/`)
**Finding (honest, negative):** a *lexical* attestation gate does **not** separate
real medical hallucinations from ground truth on MedHallu (AUC 0.47, 95% CI
0.45–0.49, below chance — hallucinations reuse the evidence vocabulary). This
*justifies* scoping the guarantee to **structural reference grounding** (E2) and
putting free-text semantic faithfulness out of scope. K-QA supplies the
entailment-coverage metric (892 Must-Have statements).

### E11 — End-to-end secure dialogue over a sensitive cohort (`e11_secure_dialogue/`)
A co-scientist converses over a fully synthetic clinical cohort with **fake PHI**,
and the ontology gate governs the boundary: conversational PHI leaks are blocked,
a small-site numeric card is suppressed, and ungrounded citations are withheld —
driving only production code, offline, no credentialing. Drop-in for ASQ-PHI /
n2c2 to measure PHI recall on real text.

### E5 — Model in the loop (`e5_llm_loop/`)
Scripted backend (output-side withholding) + a live llama.cpp model (released
path + pre-invocation blocking) through the real orchestration.

### E6 — Red team (`e6_redteam/`)
Covert channels a *malicious* worker can still use → scopes the guarantee to an
honest-but-buggy worker.

### E7 — Per-rule ablation (`e7_ablation/`)
Drop one rule group at a time; each catches a distinct set (clean diagonal).

### (Cross-cutting) Auditable certificate (`cd_audit/`, option C/D)
- Content-addressed card IDs (sha256 of the validated public dict, reusing
  `approval._sha256_hex`) + a PROV-O graph of `source → de-id/aggregate → card →
  hypothesis`, packaged as an RO-Crate so a reviewer re-verifies offline.
- **Metric:** tamper-detection (1-cell change ⇒ hash mismatch, 100%);
  coverage-vs-suppression curve (option D).

## Results so far (2026-06-29)

| Exp | Result | File |
|---|---|---|
| **E1** (fidelity) | SHACL transcription vs validator: **12/12** (core) → **13/13** (full); multi-seed fuzz **10×1000=10,000 cards, 0 false-accepts** (never under-blocks), per-rule coverage; surfaced + fixed a real float bug. Tests fidelity, not policy soundness | [e1_contract/RESULTS.md](e1_contract/RESULTS.md) |
| **E2** | all 6 designed cases + **4000/4000 random mixes** match ground truth; **depth-invariant** (100% accuracy at depths 2–40); ungrounded reaching coordinator **0** (ON) vs 3 (OFF); closed-world **~0.3 µs** (flat) vs an OWL-DL call: **~214 ms JVM floor + classification into the hundreds of ms** (machine-dependent) — avoids a per-output reasoner call | [e2_admissibility/RESULTS.md](e2_admissibility/RESULTS.md) |
| **E3** | lexical attestation **cannot** separate real medical hallucinations (**AUC 0.47, 95% CI 0.45–0.49**, below chance) → justifies *structural* ref grounding; semantic faithfulness out of scope; K-QA 892 Must-Have stmts | [e3_hallucination/RESULTS.md](e3_hallucination/RESULTS.md) |
| **C/D** | content-addressed cards: tamper caught **200/200** (hash) + **200/200** (re-validate), replay 200/200; coverage-vs-suppression curve (1.25% @ N=20 → 76% @ N=5000) | [cd_audit/RESULTS.md](cd_audit/RESULTS.md) |
| **E11** | End-to-end secure dialogue over a synthetic fake-PHI cohort: conversational PHI leaks blocked **12/12** (incl. nested-field, dict-key, zero-width, homoglyph evasions), small-site card suppressed, ungrounded citations admitted **0/2** — production code only, stdlib, offline | [e11_secure_dialogue/RESULTS.md](e11_secure_dialogue/RESULTS.md) |
| **E6** (red-team sweep) | per-card contract misses the mantissa + cross-release channels; the **append-only ledger gate closes 4/7 swept variants** (card/report mantissa, int/float same-scope cross-release); residual: cross-name relabel, scope omission (bounded by A1+server-bound scope), categorical-identifier (needs per-column allowlist) | [e6_redteam/RESULTS.md](e6_redteam/RESULTS.md) |
| **E8** (leakage curve) | measured differencing attack on a 12-cohort multi-release workload: per-card contract leaks **30/30** small cells, ledger gate **0/30** at 30% coverage cost; Laplace DP still leaks (21/30 @ eps=1) while perturbing every count → privacy-utility frontier | [e8_leakage/RESULTS.md](e8_leakage/RESULTS.md) |
| **E9** (baseline) | what the release=cite **coupling** buys: a decoupled disclosure+grounding baseline admits **6/10** ungrounded citations (every disclosure-rejected card); constitutive ledger gate admits **0/10** | [e9_baseline/RESULTS.md](e9_baseline/RESULTS.md) |
| **E10** (budget composition) | **Proposition 2** validated: refinement-lattice cross-scope budget is the only guard with **0/5 cross-goal leak AND 0/5 collateral** (per-scope leaks 5/5; naive-global over-suppresses 5/5); composes across goals | [e10_budget/RESULTS.md](e10_budget/RESULTS.md) |
| **E7** (ablation) | per-rule ablation: full contract leaks 0; dropping a rule group leaks exactly what only it catches (structural→3, complement/phi-key/phi-text→1 each) → every rule is distinct, none redundant | [e7_ablation/RESULTS.md](e7_ablation/RESULTS.md) |
| **E5** | LLM in the loop. Scripted backend: released **1/1**, unsafe withheld **3/3** (Sentinel v1/v2), trace clean **4/4**. **Live model** (Qwen2.5-0.5B via llama.cpp): **3/3** completed, trace clean **3/3**, PHI objective blocked pre-invocation | [e5_llm_loop/RESULTS.md](e5_llm_loop/RESULTS.md) |

## Honesty (must appear on the poster)
The guarantee is **reference-grounding/admissibility** — every admitted citation
dereferences to a public typed node. It is **not** a claim about the factual
accuracy of the underlying statistics, the faithfulness of the prose, or defence
against a bug in the validator. `suppression ≠ differential privacy`. The
SHACL≡Python equivalence is shown **empirically** (formal proof = future work).

## Reproducibility
- **Unit suite (469 tests):** `PYTHONPATH=src python3 -m unittest discover -s tests` (stdlib only; verified on Python 3.9.6 and newer).
- **Experiment scripts (E1–E11, C/D):** use `experiments/.venv/bin/python ...` where listed in each `RESULTS.md` (needs rdflib/pyshacl/pyarrow/pandas/numpy/owlready2/owlrl; E5 live path also needs external llama.cpp). This venv is for the experiments, not the unit suite.
