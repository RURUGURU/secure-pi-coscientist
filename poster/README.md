# Poster

Medical-informatics poster: **"Releasable = Citable"** — one SHACL evidence
contract that makes disclosure-control the grounding gate for a private clinical
co-scientist.

## Contents
- [`PLAN.md`](PLAN.md) — master plan (poster + data + experiments + GitHub).
- [`poster_content.md`](poster_content.md) — full section text, ready to map into LaTeX.
- [`references.bib`](references.bib) — verified BibTeX (real sources only).
- [`figures/`](figures/) — diagrams + auto-generated result figures.
- `poster.tex` — **add your LaTeX template here** (see below).

Background/novelty rationale: [`../docs/poster_novelty_2026.md`](../docs/poster_novelty_2026.md).

## ➜ Drop your LaTeX template here
Put your poster template (e.g. `poster.tex` + any `.cls`/`.sty`, such as
`beamerposter`, `tikzposter`, or a venue template) into this folder. Once it is
here I will:
1. wire the section text from `poster_content.md` into the template,
2. use `references.bib` for citations,
3. drop figures into `figures/`,
4. build it to PDF.

## Build (after the template is added)
```bash
cd poster
latexmk -pdf poster.tex        # or: pdflatex poster.tex && bibtex poster && pdflatex ...
```
(No template is committed yet, so there is nothing to build until you add one.)
