# E11 -- Secure co-scientist dialogue over a sensitive clinical cohort

The co-scientist dialogue path and the ontology disclosure gate run end-to-end
on a fully synthetic sensitive cohort (fake PHI), driving **only production
code** (no re-implementation), offline on Linux with no credentialing. This
experiment stresses the paper's actual failure surface: public conversational
text and cards that may accidentally carry identifiers or unreleased citations.

## Run

```bash
PYTHONPATH=src python3 experiments/e11_secure_dialogue/run_secure_dialogue.py
```

stdlib-only; deterministic (`seed=20260704`); no venv, no network, no data download.

## Data

Fully synthetic cohort of 200 fabricated patients (`synthetic_cohort.py`): each
has a free-text note carrying realistic **fake** PHI (name, MRN, patient code,
DOB, SSN, phone, email, image path) plus a tabular registry row (age, site, DR
grade). Because the guarantee is *structural* (a payload that fails the gate
cannot exist in the ledger), the gate's code path is identical for fake vs. real
identifiers -- fake PHI verifies the mechanism while keeping the evidence itself
release-safe and reproducible.

**Drop-in for real distributions (to measure PHI recall):** ASQ-PHI (MIT,
Mendeley DOI 10.17632/csz5dzp7nx.1; 1,051 adversarial clinical queries, 2,973
labeled HIPAA Safe-Harbor PHI elements) or ai4privacy/pii-masking-300k (~225k
labeled examples). Credentialed real narrative with gold PHI spans: n2c2/i2b2
2014 de-identification corpus (DUA; evaluation/testing permitted). MIMIC-IV-Note
ships de-identified with **no** gold PHI spans and is a poor fit for a de-id gate.

## Results (2026-07-04, Python 3.9, this Linux host)

| Part | drives | result |
|---|---|---|
| **1** disclosure gate on conversational **text** (claim 1) | `contracts.release.validate_public_payload` | clean messages released **4/4**; PHI leaks blocked **12/12** |
| **2** small-cell guard on numeric **registry** cards (claim 1) | `addons.data_common.safe_count_table` + `contracts.cards.validate_public_release` | full-cohort card PASS; small-site raw **BLOCKED** (`small_count`); suppressed card **PASS** |
| **3** closed-world citation **grounding** (claim 2) | `goals.store.GoalStore._released_evidence_refs` | admit/withhold **4/4**; **0** ungrounded citations admitted |

Part 1 blocks every leak channel, including two evasions the normalizer defeats:
a **zero-width space** inside a patient code and a **full-width homoglyph** code
(NFKC-folded), plus PHI hidden in a nested **table row** and in a dict **key**.

Part 3 also shows the claim-(1)/claim-(2) coupling directly: a PHI-bearing card
is rejected by the constitutive gate, so it is **never in the released set R**,
so a hypothesis citing it is withheld with `insufficient_evidence` -- *no card,
no claim*.

## Honest scope

- All PHI is synthetic; this verifies the **mechanism**, not PHI recall on real
  clinical text (that needs ASQ-PHI / n2c2, see above).
- The gate is a rule-based denylist over a deliberate over-approximation of PHI
  patterns; free-text *semantic* leakage (paraphrased identity) is out of scope
  (consistent with E3's negative result on lexical grounding).
- `exit 0` iff clean 4/4 released AND leaks 12/12 blocked AND numeric guard
  behaves AND 0 ungrounded admitted.
