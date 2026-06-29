"""E1 fuzz / property test -- SHACL(core+SPARQL) == production validator on RANDOM cards.

The curated corpus (run_equivalence_full.py) only has ~13 cases. This generates
thousands of random cards spanning the ENCODED rule space (adversarial counts,
table columns/values, complement totals+missing, encoded PHI text + sensitive
keys) and checks the SHACL contract agrees with cards.validate_public_release on
every one. Disagreements are printed -- they would be SHACL-encoding bugs.

The generator deliberately stays within the encoded rules (it does not emit PHI
patterns the iteration-2 shapes don't cover, e.g. filenames/UNC paths), so a
disagreement means a true divergence, not an out-of-scope Python rejection.

Run:
    experiments/.venv/bin/python experiments/e1_contract/run_fuzz.py [N]
"""

from __future__ import annotations

import random
import sys
from pathlib import Path

from pyshacl import validate
from rdflib import Graph

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SRC = ROOT / "src"
SHAPES_CORE = ROOT / "experiments" / "shapes" / "release_contract.shacl.ttl"
SHAPES_SPARQL = ROOT / "experiments" / "shapes" / "release_contract_sparql.shacl.ttl"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from pi_agent.contracts import cards  # noqa: E402
from card_to_rdf import card_to_graph  # noqa: E402

COUNT_NAMES = ["n_rows", "n_total", "n_samples", "missing_label", "missing_value", "n_cases"]
NONCOUNT_NAMES = ["auc", "accuracy", "ratio", "score"]
COUNT_VALUES = [0, 1, 2, 3, 4, 5, 6, 50, 100, -1, 3.0, 5.0, 2.5, True, "suppressed", "x", "4"]
CAT_COLS = ["split", "label", "subgroup", "class", "group", "error_type"]
CAT_VALUES = ["train", "val", "test", "class_0", "subgroup-1", "no_dr", "weird value!!", "bad val", "suppressed", 0, 123]
NUM_COLS = ["auc", "accuracy", "sensitivity", "specificity"]
NUM_VALUES = [0.9, 0.5, 1, "suppressed", True, "x"]
OTHER_COLS = ["case_note", "comment", "patient_remark"]
CLEAN_TEXT = ["aggregate class balance", "subgroup metrics summary", "model performance", "no identifiers here"]
# Encoded-PHI snippets spanning the FULL denylist (windows/unc use real backslashes).
PHI_TEXT = [
    "email jane.doe@h.org", "ssn 123-45-6789", "phone 415-555-1212",
    "uid 1.2.840.10008.1.2.3", "see http://internal/x", "case P12345", "id private-xyz123",
    "patient id ABC123", "mrn: AB1234", "accession AC-1234", "specimen-12345",
    "load /data/cohort/x", "path C:\\scans\\a", "share \\\\nas\\vol\\a",
    "file:///data/x", "scan001.dcm", "token bearer abcdef123456",
    "authorization: x", "../config",
]
SENSITIVE_KEYS = ["mrn", "ssn", "dob", "phone", "email", "patient_id", "secret",
                  "credential", "token", "password", "authorization", "url", "path",
                  "accession", "study_uid", "filename", "worker_url"]


def rand_card(rng: random.Random) -> dict:
    metrics = {}
    for _ in range(rng.randint(0, 4)):
        metrics[rng.choice(COUNT_NAMES)] = rng.choice(COUNT_VALUES)
    for _ in range(rng.randint(0, 2)):
        metrics[rng.choice(NONCOUNT_NAMES)] = rng.choice([0.5, 1, 2, "x"])
    if rng.random() < 0.3:  # complement pair
        metrics["n_total"] = rng.choice([50, 100, 6, 10])
        metrics["missing_label"] = rng.choice([2, 3, 45, 90, 98, 5])
    if rng.random() < 0.12:
        metrics[rng.choice(SENSITIVE_KEYS)] = "redme"

    tables = []
    for _ in range(rng.randint(0, 2)):
        rows = []
        for _ in range(rng.randint(0, 4)):
            row = {}
            if rng.random() < 0.85:
                row["n"] = rng.choice(COUNT_VALUES)
            for _ in range(rng.randint(0, 3)):
                r = rng.random()
                if r < 0.5:
                    row[rng.choice(CAT_COLS)] = rng.choice(CAT_VALUES)
                elif r < 0.85:
                    row[rng.choice(NUM_COLS)] = rng.choice(NUM_VALUES)
                else:
                    row[rng.choice(OTHER_COLS)] = rng.choice(["x", 1, "note"])
            rows.append(row)
        tables.append({"rows": rows})

    summary = rng.choice(CLEAN_TEXT)
    if rng.random() < 0.2:
        summary = summary + " " + rng.choice(PHI_TEXT)
    return {
        "card_id": "pub-fuzz", "title": "fuzz", "analysis_type": "class_balance",
        "status": "ok", "summary": summary, "metrics": metrics, "tables": tables,
    }


def python_accepts(card) -> bool:
    try:
        cards.validate_public_release(card)
        return True
    except Exception:
        return False


def main() -> int:
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 3000
    rng = random.Random(12345)
    shapes = Graph()
    shapes.parse(SHAPES_CORE, format="turtle")
    shapes.parse(SHAPES_SPARQL, format="turtle")

    agree = 0
    disagreements = []
    py_rej = 0
    for i in range(n):
        card = rand_card(rng)
        py = python_accepts(card)
        py_rej += (not py)
        conforms, _, _ = validate(card_to_graph(card), shacl_graph=shapes,
                                  advanced=True, inference="none")
        shacl = bool(conforms)
        if py == shacl:
            agree += 1
        elif len(disagreements) < 8:
            disagreements.append((py, shacl, card))

    print(f"fuzz cards            : {n}")
    print(f"python rejected       : {py_rej}  ({100*py_rej//n}%)  | accepted: {n-py_rej}")
    print(f"SHACL <-> validator   : {agree}/{n} ({100.0*agree/n:.2f}%)")
    if disagreements:
        print(f"\nDISAGREEMENTS (showing {len(disagreements)}):")
        for py, shacl, card in disagreements:
            print(f"  python={'acc' if py else 'rej'} shacl={'acc' if shacl else 'rej'} :: "
                  f"metrics={card['metrics']} tables={card['tables']} summary={card['summary']!r}")
    else:
        print("\nNo disagreements: SHACL contract matches the validator on all random cards.")
    return 0 if agree == n else 1


if __name__ == "__main__":
    raise SystemExit(main())
