# E3 results — What grounding gate does hallucination-free release require?

Reproduce:
```bash
experiments/.venv/bin/python experiments/e3_hallucination/run_grounding_gate.py
```

Run on 2026-06-29 (MedHallu n=1000, K-QA n=201):

```
=== E3 / MedHallu (n=1000): grounding-attestation separation ===
mean attestation  ground-truth : 0.204
mean attestation  hallucinated : 0.217
AUC (grounded > hallucinated)  : 0.474  (95% CI 0.454-0.494; below chance)
best tau=0.029: grounded-pass=93.5%  hallucinated-blocked=8.5%  (bal acc=51.0%)

  by difficulty (AUC):  easy 0.475 | medium 0.473 | hard 0.474

  hallucination categories (mean attestation; lower = easier to catch):
    Methodological and Evidence Fabrication   n=3    mean=0.148
    Mechanism and Pathway Misattribution      n=33   mean=0.166
    Misinterpretation of #Question#           n=752  mean=0.219
    Incomplete Information                     n=212  mean=0.219

=== E3 / K-QA (n=201): entailment-coverage metric ===
total Must-Have gold statements : 892 (mean 4.4/question)
total Nice-to-Have statements   : 697 (mean 3.5/question)
Must-Have entailment coverage (gold answer, tau=0.5): 75.0%
```

## The key (honest) finding — this is a *positive* result for the design
A shallow **lexical attestation** gate **cannot** separate plausible medical
hallucinations from ground truth: **AUC ≈ 0.47** (no better than chance; the
hallucinated answers actually score *slightly higher* because, by construction,
MedHallu's hallucinations **reuse the evidence's own vocabulary** — "Mechanism
Misattribution", "Misinterpretation"). The effect is flat across easy/medium/hard.

**Implication for the poster:** "is the text attested in the evidence?" is *not* a
sound hallucination gate. This empirically **motivates the contract's design and
its scope**:
1. The guarantee is **structural reference grounding** — admit iff the cited
   *card/event* resolves into the released set (E2: invented refs blocked 100%,
   0 false admits) — **not** free-text semantic checking.
2. **Semantic faithfulness of prose is explicitly out of scope** (it needs a
   separate NLI/clinician layer). E3 shows *why* over-claiming here would be wrong.

So E3 turns a limitation into a data-backed justification: the defensible,
checkable guarantee is reference-level, and the poster says so.

## K-QA — the entailment-coverage metric
K-QA gives 892 Must-Have gold statements (mean 4.4/question). We define
**grounding-completeness** = fraction of Must-Have statements an admitted
hypothesis must entail. The reference (doctor) answers attest 75% of Must-Have
statements under a τ=0.5 lexical proxy — again a *proxy*; the metric definition
(not this number) is the contribution.

## Honesty / scope
- The attestation score is a transparent lexical proxy, **not** the production
  gate; the production gate is card-level reference resolution (E2).
- E3's value is **bounding the guarantee**, not claiming free-text hallucination
  detection. A semantic-faithfulness gate (NLI/human) is future work / out of scope.
