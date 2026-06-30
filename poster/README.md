# Paper — "Releasable = Citable" (KAIA 2026 full-paper track)

KAIA 2026 full paper: one SHACL evidence contract that makes disclosure-control
the grounding gate for a private clinical co-scientist.

## Contents
- [`template/main.tex`](template/main.tex) — **the paper** (English; KAIA `kaia.cls`).
  Build: `cd template && tectonic main.tex` (or `pdflatex`+`bibtex`+`pdflatex`×2).
  Output `template/main.pdf` (~8 pp; body ~5.5 pp, within the 2–8 pp limit excl.
  references + the 1-page summary). Build artifacts (`*.pdf`, `*.aux`, …) are gitignored.
- [`template/references.bib`](template/references.bib) — verified BibTeX (real sources only).
- [`template/figures/`](template/figures/) — Fig. 2/3 PNGs (regenerate with
  `experiments/.venv/bin/python experiments/figures/make_figures.py`); Fig. 1 is inline TikZ.
- [`main_ko.md`](main_ko.md) — **Korean companion translation** (reference only; the
  submission is the English PDF).
- [`PLAN.md`](PLAN.md) — workstream status.

Background/novelty rationale: [`../docs/poster_novelty_2026.md`](../docs/poster_novelty_2026.md).
Experiments behind every number: [`../experiments/`](../experiments/).

## Submission notes (KAIA EasyChair)
- Paper PDF: **English** (incl. abstract) — as in `main.tex`.
- EasyChair web form: **Title in English, Abstract in Korean** (paste the Korean
  abstract from `main_ko.md`). Single-blind → keep real author names.
- TODO before submission: fill the author/affiliation placeholders in `main.tex`.
