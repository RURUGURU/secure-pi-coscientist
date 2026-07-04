# Paper — "Ontology-Gated Ledger Workflow for Clinical LLM Output Release" (KAIA 2026 full-paper track)

One workflow over an append-only ledger for the handoff between a private
clinical-data worker and a public coordinator. LLM/analysis outputs are checked
against SHACL ontology disclosure rules before egress; only admitted payloads
become ledger events. The LLM proposes text or cards, but the ontology gate
checks encoded PHI-denylist, small-cell, allowlist, complement, and
unreleased-reference constraints. The released ledger is then the only
admissible citation source.

## Contents
- [`template/main.tex`](template/main.tex) — **the paper** (English; KAIA `kaia.cls`),
  3 pages (2-page body + 1-page summary). Build:
  `cd template && pdflatex main && pdflatex main && cp main.pdf ../main.pdf`.
  Output → [`main.pdf`](main.pdf).
- [`main_ko.tex`](main_ko.tex) — **Korean companion**, written directly in LaTeX
  (same `kaia.cls`, `kotex` for Hangul; no Markdown/Python step). Build:
  `cp main_ko.tex template/ && cd template && xelatex main_ko && xelatex main_ko && cp main_ko.pdf ../main_ko.pdf`.
  Needs `texlive-xetex` + `texlive-lang-korean`. Output → [`main_ko.pdf`](main_ko.pdf).
- [`template/references.bib`](template/references.bib) — verified BibTeX (real sources).

Experiments behind every number: [`../experiments/`](../experiments/).

## Submission notes (KAIA EasyChair)
- Paper PDF: **English** (`main.pdf`). Single-blind → keep real author names.
- EasyChair web form: **Title in English, Abstract in Korean** (from `main_ko.tex`).
- Before submission: confirm the author/affiliation block and EasyChair metadata match.
