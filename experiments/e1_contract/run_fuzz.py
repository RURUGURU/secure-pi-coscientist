"""E1 fuzz / property test -- SHACL(core+SPARQL) vs the production validator.

This tests ENCODING FIDELITY (Python validator vs its SHACL transcription), not
policy soundness. The generator samples random cards inside the encoded rule
space (adversarial counts, table columns/values incl. PHI in cells and keys,
complement totals+missing, encoded PHI text + sensitive keys). The SHACL PHI
regexes are a deliberate OVER-approximation (\\d->[0-9], \\s->space, \\b dropped),
so the safety-relevant direction is "SHACL never under-blocks": we report
FALSE-ACCEPTs (SHACL accepts while Python rejects) separately and require 0.

Reports, over multiple seeds: mean/min two-sided agreement, the false-accept
count (must be 0), and a per-rule coverage table (which validator branch fired).

Run:
    experiments/.venv/bin/python experiments/e1_contract/run_fuzz.py [cards_per_seed] [n_seeds]
"""

from __future__ import annotations

import random
import sys
from collections import Counter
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
COUNT_VALUES = [0, 1, 2, 3, 4, 5, 6, 50, 100, -1, 3.0, 5.0, 2.5, True, "suppressed", "x", "4"]
CAT_COLS = ["split", "label", "subgroup", "class", "group", "error_type"]
# categorical values: allowlisted-OK, structurally-OK-but-PHI, and bad-key
CAT_VALUES = ["train", "val", "class_0", "subgroup-1", "weird value!!", "suppressed", 0,
              "P12345", "private-xyz", "AB1234"]  # last 3: pass key-regex, may trip PHI text
NUM_COLS = ["auc", "accuracy", "sensitivity", "specificity"]
NUM_VALUES = [0.9, 0.5, 1, "suppressed", True, "x"]
OTHER_COLS = ["case_note", "comment", "mrn", "patient_id"]  # incl. sensitive KEY names in cells
CLEAN_TEXT = ["aggregate class balance", "subgroup metrics", "model performance", "no identifiers"]
PHI_TEXT = ["email a@b.org", "ssn 123-45-6789", "phone 415-555-1212", "uid 1.2.3.4.5.6",
            "see http://x/y", "case P12345", "private-xyz1", "mrn: AB1234", "scan001.dcm",
            "path C:\\a\\b", "../etc/x"]
SENSITIVE_KEYS = ["mrn", "ssn", "dob", "phone", "email", "patient_id", "secret", "token", "url"]


def rand_card(rng: random.Random) -> dict:
    metrics = {}
    for _ in range(rng.randint(0, 4)):
        metrics[rng.choice(COUNT_NAMES)] = rng.choice(COUNT_VALUES)
    if rng.random() < 0.3:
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
                    row[rng.choice(CAT_COLS)] = rng.choice(CAT_VALUES)  # incl. PHI-in-cell
                elif r < 0.8:
                    row[rng.choice(NUM_COLS)] = rng.choice(NUM_VALUES)
                else:
                    row[rng.choice(OTHER_COLS)] = rng.choice(["x", 1, "note"])  # bad / sensitive key in cell
            rows.append(row)
        tables.append({"rows": rows})
    summary = rng.choice(CLEAN_TEXT)
    if rng.random() < 0.25:
        summary = summary + " " + rng.choice(PHI_TEXT)
    return {"card_id": "pub-fuzz", "title": "fuzz", "analysis_type": "class_balance",
            "status": "ok", "summary": summary, "metrics": metrics, "tables": tables}


def python_reject_reason(card) -> str | None:
    try:
        cards.validate_public_release(card)
        return None
    except Exception as exc:  # noqa: BLE001
        msg = str(exc)
        for key in ("small_count", "small_cell", "complement", "non_aggregate", "unexpected_table_column",
                    "non_public_table_key_value", "negative_count", "boolean_count", "non_numeric",
                    "non_finite", "sensitive", "phi", "blocked"):
            if key in msg:
                return key
        return "other"


def main() -> int:
    per_seed = int(sys.argv[1]) if len(sys.argv) > 1 else 1500
    n_seeds = int(sys.argv[2]) if len(sys.argv) > 2 else 10
    shapes = Graph()
    shapes.parse(SHAPES_CORE, format="turtle")
    shapes.parse(SHAPES_SPARQL, format="turtle")

    rates, false_accepts, over_blocks = [], 0, 0
    coverage = Counter()
    total = 0
    for s in range(n_seeds):
        rng = random.Random(1000 + s)
        agree = 0
        for _ in range(per_seed):
            card = rand_card(rng)
            reason = python_reject_reason(card)
            py = reason is None
            coverage["accept" if py else reason] += 1
            conforms, _, _ = validate(card_to_graph(card), shacl_graph=shapes, advanced=True, inference="none")
            shacl = bool(conforms)
            if py == shacl:
                agree += 1
            elif shacl and not py:
                false_accepts += 1   # DANGEROUS: SHACL under-blocks
            else:
                over_blocks += 1     # safe: SHACL over-blocks
            total += 1
        rates.append(100.0 * agree / per_seed)

    print(f"seeds={n_seeds}  cards/seed={per_seed}  total={total}")
    print(f"two-sided agreement: mean={sum(rates)/len(rates):.2f}%  min={min(rates):.2f}%")
    print(f"FALSE-ACCEPTs (SHACL accepts, Python rejects) : {false_accepts}   <-- safety-critical, must be 0")
    print(f"over-blocks   (SHACL rejects, Python accepts) : {over_blocks}   (safe direction)")
    print("\nper-rule coverage (which validator branch fired):")
    for k, v in coverage.most_common():
        print(f"  {k:<28} {v:>6}  ({100*v//total}%)")
    ok = false_accepts == 0
    print(f"\nfidelity: SHACL never under-blocks the validator on {total} random in-scope cards"
          if ok else "\nFAIL: SHACL under-blocked -- fix the shapes")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
