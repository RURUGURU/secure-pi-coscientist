# Master plan — "Releasable = Citable" poster + experiments

Branch: `poster-ontology-experiments`. Foundation:
[`../docs/poster_novelty_2026.md`](../docs/poster_novelty_2026.md).

**Thesis.** In a coordinator/worker secure co-scientist, the *same* SHACL/OWL contract that
makes an aggregate evidence card **release-admissible** (disclosure control + PHI)
also makes it the **only** thing an LLM hypothesis may **cite**. One contract,
two guarantees: privacy-safe release ⇔ hallucination-free (reference-grounded)
citation. Demonstrated on a running coordinator/worker + llama.cpp system with open/synthetic
data.

---

## Workstreams & status

Legend: ✅ done · 🔜 next · ⏳ blocked/waiting · ◻ planned

### W1 — Repo scaffolding & data
- ✅ Branch `poster-ontology-experiments`.
- ✅ `poster/`, `data/`, `experiments/` skeletons.
- ✅ `data/download_all.py` (stdlib) + run: RetinaMNIST, PubMedQA, K-QA, MedHallu
  downloaded; `data/raw/MANIFEST.json` (sha256 + license). Raw data gitignored.
- ◻ Optional: Synthea cohort generation (needs Java) — script + doc only for now.

### W2 — Paper authoring (KAIA full-paper track)
- ✅ **`template/main.tex`** — full paper written into the KAIA template and built
  to PDF with tectonic (~8 pp; body ~5.5 pp within the 2–8 pp limit).
- ✅ `template/references.bib` — verified BibTeX (cited refs confirmed to exist).
- ✅ Figures: Fig. 1 inline TikZ (the worker → SHACL gate → the coordinator closed citable set →
  ADMIT/WITHHELD); Fig. 2 (latency) + Fig. 3 (coverage) PNGs from
  `experiments/figures/make_figures.py`.
- ✅ `main_ko.md` — Korean companion translation (reference; submission is English).
- ◻ TODO (user): fill author/affiliation placeholders; paste the Korean abstract
  into the EasyChair form (title English, abstract Korean).

### W3 — Experiments (evidence for the poster)
- 🔜 **E1 Release-Grounding Contract** (`experiments/e1_contract/`): author SHACL
  shapes mirroring the validator; `run_equivalence.py` checks SHACL ⇔ Python
  validator on a safe/unsafe card corpus; produce the headline "passes grounding
  but WITHHELD by disclosure-control" case. Metrics: release-soundness (100%),
  validator↔SHACL agreement.
- ◻ **E2 Closed-world admissibility** (`experiments/e2_admissibility/`): instrument
  `store._released_evidence_refs`; admit/withhold accuracy + O(claims×refs)
  latency vs optional DL baseline.
- ◻ **E3 Hallucination gated** (`experiments/e3_hallucination/`): K-QA + MedHallu
  through the gate; hallucination rate gate-off vs gate-on, entailment coverage,
  by MedHallu difficulty tier.
- ◻ **Audit (C/D)**: content-addressed card IDs + PROV-O graph + RO-Crate;
  tamper-detection + coverage-vs-suppression curve.

### W4 — GitHub upgrade (do alongside experiments)
- 🔜 Commit W1+W2 scaffolding; push branch; open draft PR.
- ◻ Add `experiments/.venv` (gitignored) + CI note (experiments are opt-in, not in
  the stdlib-only main test suite).
- ◻ Keep the main suite green (451 tests) — experiments live outside `src/`.
- ◻ Land E1→E3 as separate commits; update README with a "Research / poster" section.

---

## Sequencing (critical path)

1. **W1 ✅ → W2 content ✅ → push (W4)**  ← *we are here*
2. **E1** (SHACL shapes + equivalence) — the core novelty made executable.
3. **E3** (hallucination numbers) — the headline metric for the audience.
4. **E2 + Audit** — soundness/latency + reproducibility certificate.
5. ✅ Figures generated → paper filled (`template/main.tex`) → PDF built.

## Dependencies / environment
- Main package stays **stdlib-only**; experiment deps isolated in
  `experiments/.venv` (`experiments/requirements.txt`: rdflib, pyshacl, pyarrow…).
- Datasets reproduced via `data/download_all.py` (no credentialed data in default).
- llama.cpp already wired in the repo for the live E3 gate demo.

## Risks & mitigations
- *"Just re-encoding the validator in SHACL"* → foreground the **releasable=citable
  equivalence** as the conceptual claim; lead E2 with **soundness**, not speed.
- *Overclaiming "zero hallucination"* → state the guarantee scope (reference-
  grounding, not factuality) on the poster (see novelty doc §5).
- *SNOMED CT licensing* → default typing via LOINC/OMOP-public/Mondo/HPO; SNOMED
  only in the credentialed extension.
- *Reasoner latency for a DL baseline* → keep E2's DL comparison optional.

## What I need from you
- Drop the **LaTeX poster template** into `poster/` (e.g. `poster.tex` + class/sty).
  I'll wire `poster_content.md` + `references.bib` into it and build.
- (Optional) target venue/deadline so I can size the experiments.
