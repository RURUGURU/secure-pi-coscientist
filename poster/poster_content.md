# Poster content — section text (drop into the LaTeX template)

> Source text for `poster.tex`. Citations use the keys in `references.bib`.
> Numbers marked `[E1]/[E2]/[E3]` are filled from the experiments. Keep the
> honesty caveats verbatim — this is a poster about *not* hallucinating.

**Title:** *Releasable = Citable: One SHACL Evidence Contract Making
Disclosure-Control the Grounding Gate for a Private Clinical Co-Scientist*

**Authors / affiliation:** _(fill in)_

---

## 1. Background & problem

- Medical-LLM hallucination is a clinical-safety risk \cite{medhall-found-2025,medhallu-2025}.
- Two mitigation families: ontology/KG **grounding** \cite{ontokg-clinqa-2026,kg-survey-2024}
  and post-hoc **attribution** \cite{ais-2023,sourcecheckup-2025}; a newer
  **preventive gate** abstains on SHACL-invalid claims \cite{licensing-oracle-2025,pcn-2025}.
- Independently, statistical disclosure control + PHI de-identification are mature
  \cite{sacro-2025,hipaa-deid-2024,kanon-attack-2025}.
- **Gap:** *releasable?* (privacy) and *citable?* (anti-hallucination) are always
  **two separate gates**. No prior work makes the **privacy-released set itself the
  truth set the LLM may cite**.

## 2. Contribution

A single **Release-Grounding Contract**: the same typed object that crosses the
PC2→PC1 privacy boundary is the *only* object an LLM hypothesis may cite.
- **One ontology/SHACL contract** encodes both disclosure control (small-cell
  suppression `n≥5`, positive table-column allowlist, complement-differencing
  guard, PHI denylist) and grounding admissibility.
- **Closed-world admissibility (B):** because the privacy boundary makes the
  released set the *complete* universe, "claim admissible ⇔ every cited term
  resolves into ReleasedRefs" is **sound, terminating, O(claims×refs)** — no
  OWL-DL reasoning \cite{ontoconstrained-2026}.
- **Auditable (C/D):** content-addressed card IDs \cite{trusty-uris-2014} + a
  PROV-O \cite{prov-o-w3c} graph in an RO-Crate \cite{ro-crate} let a third party
  re-verify "release-safe AND grounded" offline.

**Delta vs nearest prior art (Licensing Oracle \cite{licensing-oracle-2025}):**
its truth set is a *freely utterable* KG with no privacy step; here the truth set
*is* the gated, PHI-screened aggregate release — *citable* is conditioned on
*releasable*.

## 3. Methods (central diagram)

```
            PC2 (private data + llama.cpp + analysis addons)
                              │  aggregate cards
                              ▼
   ┌──────────────────────────────────────────────────────────┐
   │   SHACL / OWL RELEASE-GROUNDING CONTRACT (one gate)        │
   │   • PHI key/text denylist        • small-cell n≥5          │
   │   • positive table-column allow  • complement-diff guard   │
   │   • bytes/ASCII-key/recursion bounds                       │
   └──────────────────────────────────────────────────────────┘
                              │  well-typed ⇔ release-admissible ⇔ citable
                              ▼
            PC1 — CLOSED CITABLE SET  { card_id, event_id, report_id }
                              │
        LLM hypothesis ──► all cited refs dereference into the set?
                              ├─ yes ─► ADMIT
                              └─ no  ─► WITHHELD (insufficient_evidence /
                                                 release_validation_failed)
```
Implemented in `contracts/cards.py`, `contracts/release.py`,
`contracts/harness.py` (`pi_agent_public_harness.v1`), `goals/store.py`.

## 4. Evaluation

Open/synthetic, reproducible (no credentialed data): RetinaMNIST \cite{medmnist-v2},
PubMedQA \cite{pubmedqa}, K-QA \cite{kqa}, MedHallu \cite{medhallu-2025};
typing via LOINC \cite{loinc} / OMOP \cite{athena} / Mondo–HPO \cite{mondo};
FHIR R5 \cite{fhir-r5} + PROV-O + SHACL \cite{shacl-w3c}.

| Axis | Metric | Baseline | Result |
|---|---|---|---|
| Release soundness | % unsafe payloads blocked | gate-off | **8/8 (100%)** [E1] |
| Contract fidelity | SHACL ⇔ Python validator agreement | — | **12/12 (100%)** [E1] |
| Admissibility | admit/withhold accuracy; ungrounded reaching PC1 | gate-off | **6/6; 0 vs 3** [E2] |
| Latency | per-check, vs released-set size | OWL-DL (HermiT/ELK) | **linear, ~0.2 ms/event, reasoner-free** [E2] |
| Hallucination (structural) | ungrounded *references* reaching PC1 | gate-off | **0** [E2] |
| Hallucination (semantic) | lexical attestation separates real medical hallucinations? | — | **AUC 0.47 → insufficient; out of scope** [E3] |
| Grounding metric | entailment coverage (K-QA Must-Have) | — | **892 stmts, mean 4.4/q** [E3] |
| Audit (C) | tamper-detection; offline replay | — | **200/200 hash + 200/200 re-validate** [C] |
| Coverage (D) | grounding coverage vs suppression | — | **1.25%@N=20 → 76%@N=5000** [D] |
| End-to-end (E4) | real model → evidence cards → contract | — | **AUC 0.800; 7/7 cards admissible; small cohort suppressed** [E4] |
| Contract fidelity (fuzz) | SHACL ⇔ validator on random cards | — | **5000/5000** (found+fixed a float bug) [E1] |
| LLM in the loop (E5) | generated hypothesis released only if release-safe | gate-off | **released 1/1, withheld 3/3, trace clean 4/4** [E5] |

**Headline figure:** a hypothesis that passes a generic grounding check yet is
`WITHHELD` because it violates the disclosure-control SHACL shape — one image
showing privacy and grounding are the *same* decision (E1 `HEADLINE_small_class`).

**E3 (honest, design-justifying):** a *lexical* attestation gate cannot separate
plausible medical hallucinations from ground truth (AUC≈0.47 on MedHallu — they
reuse the evidence's vocabulary). This is *why* the guarantee is **structural
reference grounding** (E2: invented refs blocked 100%, 0 false admits), and why
**semantic faithfulness of prose is explicitly out of scope**.

## 5. Limitations (honesty)

- Guarantee = **reference-grounding/admissibility** (every admitted citation
  dereferences to a public typed node) — **not** factual accuracy of the
  statistics, prose faithfulness, or defence against a validator bug.
- `suppression ≠ differential privacy`.
- SHACL ≡ Python validator shown **empirically**; formal proof = future work.
- Closed-world soundness assumes the released set is complete.

## 6. Conclusion

Binding statistical disclosure control to LLM grounding in one typed contract
gives a private clinical co-scientist a single, auditable rule — **no card, no
claim** — that is privacy-safe and hallucination-free *by construction* (for
reference grounding), demonstrated on a running system.
