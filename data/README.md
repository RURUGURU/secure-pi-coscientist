# Datasets — poster evaluation stack

All resources here are **open or synthetic and license-clean**, so the evaluation
is reproducible without any credentialed data. Raw files are **not committed**
(see `.gitignore`); reproduce them with:

```bash
python3 data/download_all.py            # fetch what is missing
python3 data/download_all.py --force    # re-download everything
python3 data/download_all.py --only kqa pubmedqa
```

Every artifact is recorded in [`raw/MANIFEST.json`](raw/MANIFEST.json) with its
size, **sha256**, source URL and license, so a third party can verify the exact
bytes used (this doubles as the content-addressing demo for poster option C).

## Primary stack (downloaded by `download_all.py`)

| Dataset | Role in the experiments | Access / License | Source |
|---|---|---|---|
| **MedMNIST v2 — RetinaMNIST** | PC2 source data → aggregate cards (class balance, train/val/test split-leakage, subgroup AUC) | open / CC BY 4.0 | https://medmnist.com/ , https://zenodo.org/records/10519652 |
| **PubMedQA (`ori_pqal.json`)** | shared evidence corpus; yes/no/maybe class-balanced count cards | open / MIT | https://github.com/pubmedqa/pubmedqa |
| **K-QA** (`questions_w_answers.jsonl`, `NLI_medical_annotator.csv`) | entailment/hallucination eval: Must-Have **entailment = grounding coverage**, **contradiction = hallucination** | open / MIT | https://github.com/Itaymanes/K-QA |
| **MedHallu** (`pqa_labeled.parquet`) | binary hallucination-detection benchmark (does the gate block plausible-but-hallucinated answers?) | open / MIT | https://huggingface.co/datasets/UTAustin-AIHealth/MedHallu |

> MedHallu ships as parquet — parse it inside the experiments venv (`pyarrow`/`pandas`,
> see [`../experiments/requirements.txt`](../experiments/requirements.txt)). Everything else is plain JSON/CSV/npz
> parseable with the stdlib.

## Ontologies / terminologies / contract standards

These are pulled by the experiment code (not bundled here), and chosen so the
**default build is fully redistributable**:

- **Redistributable grounding layer**: LOINC (royalty-free, registration), OMOP/Athena
  *public* vocabularies, Mondo + HPO (OBO, CC BY 4.0).
- **Contract standards**: FHIR R5 (CC0), PROV-O (W3C), SHACL (W3C), RO-Crate.
- ⚠️ **SNOMED CT / UMLS are licensed and non-redistributable** → used only in the
  optional "real-world extension", never in the default synthetic artifact.

## Real-world extension (NOT downloaded here — credentialed)

Add these **only** under their own license / DUA / IRB / CITI process, to argue
generalization beyond synthetic data:

- **ArchEHR-QA** (PhysioNet credentialed) — sentence-level citation required;
  the closest public mirror of an attributable PC2→PC1 release contract.
- **MIMIC-IV-Note** (PhysioNet credentialed), **n2c2 2014 de-id** (registration + DUA)
  — stress-test the de-id gate / PHI-leak detection on real clinical free-text.
- **UCI Adult** (CC BY 4.0), **NIST 2018 DP Synthetic Data Challenge** (US Gov public)
  — standard benchmarks to quantify small-cell suppression / k-anonymity / DP release.

## License / IRB note

The primary stack is open/synthetic and can be redistributed as an IRB-exempt
artifact **with attribution**. Credentialed resources above require separate
authorization and must never be committed to this repository.
