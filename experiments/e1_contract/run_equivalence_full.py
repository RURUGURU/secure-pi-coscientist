"""E1 iteration 2 -- FULL Release-Grounding Contract: SHACL(core+SPARQL) <=> validator.

Extends run_equivalence.py with the cross-field + text rules
(complement-differencing, PHI sensitive keys, PHI text) expressed as SHACL-SPARQL,
so the SHACL contract now covers the whole production validator family. Runs an
extended corpus through both gates and reports agreement.

Run:
    experiments/.venv/bin/python experiments/e1_contract/run_equivalence_full.py
"""

from __future__ import annotations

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


def _card(card_id, metrics=None, tables=None, summary="synthetic demo evidence"):
    return {
        "card_id": card_id, "title": "demo card", "analysis_type": "class_balance",
        "status": "ok", "summary": summary, "analysis_scope": "dataset:synthetic_cohort",
        "metrics": metrics or {}, "tables": tables or [], "caveats": [],
        "suppression_applied": False,
    }


CORPUS = [
    # --- structural (iteration 1 rules), must still agree under full shapes ---
    ("safe_basic", _card("pub-001", metrics={"n_rows": 100, "missing_label": 10},
                         tables=[{"rows": [{"n": 50, "split": "train"}, {"n": 50, "split": "val"}]}]), True),
    ("small_metric", _card("pub-101", metrics={"n_rows": 3}), False),
    ("table_bad_column", _card("pub-106", tables=[{"rows": [{"n": 10, "case_note": "x"}]}]), False),
    # --- complement-differencing (H-4) ---
    ("complement_ok", _card("pub-201", metrics={"n_rows": 100, "missing_label": 90}), True),
    ("complement_block", _card("pub-202", metrics={"n_rows": 100, "missing_label": 98}), False),
    # --- PHI text ---
    ("phi_email", _card("pub-301", metrics={"n_rows": 100}, summary="contact me at jane.doe@hospital.org"), False),
    ("phi_ssn", _card("pub-302", metrics={"n_rows": 100}, summary="record 123-45-6789 reviewed"), False),
    ("phi_http", _card("pub-303", metrics={"n_rows": 100}, summary="see http://internal.example/x"), False),
    ("phi_patient_code", _card("pub-304", metrics={"n_rows": 100}, summary="case P12345 enrolled"), False),
    ("phi_dicom_uid", _card("pub-305", metrics={"n_rows": 100}, summary="uid 1.2.840.10008.1.2.3 stored"), False),
    # --- PHI sensitive key ---
    ("sensitive_key_mrn", _card("pub-401", metrics={"n_rows": 100, "mrn": "redme"}), False),
    ("sensitive_key_ssn", _card("pub-402", metrics={"n_rows": 100, "ssn": "redme"}), False),
    # --- clean control with many benign fields ---
    ("clean_rich", _card("pub-501", metrics={"n_rows": 200, "missing_label": 12},
                         tables=[{"rows": [{"n": 120, "label": "no_dr", "auc": 0.9},
                                           {"n": 80, "label": "referable"}]}],
                         summary="aggregate class balance and AUC, no identifiers"), True),
]


def python_accepts(card) -> bool:
    try:
        cards.validate_public_release(card)
        return True
    except Exception:
        return False


def main() -> int:
    shapes = Graph()
    shapes.parse(SHAPES_CORE, format="turtle")
    shapes.parse(SHAPES_SPARQL, format="turtle")

    rows = []
    agree = 0
    for name, card, expected in CORPUS:
        py = python_accepts(card)
        conforms, _, _ = validate(card_to_graph(card), shacl_graph=shapes,
                                  advanced=True, inference="none")
        shacl = bool(conforms)
        ok = (py == shacl)
        agree += ok
        rows.append((name, expected, py, shacl, ok))

    w = max(len(r[0]) for r in rows)
    print(f"{'case'.ljust(w)}  exp  python  shacl  agree")
    print("-" * (w + 30))
    for name, expected, py, shacl, ok in rows:
        ex = "acc" if expected else "rej"
        print(f"{name.ljust(w)}  {ex}  {('acc' if py else 'rej'):>6}  "
              f"{('acc' if shacl else 'rej'):>5}  {'OK' if ok else 'XX':>5}")
    n = len(rows)
    unsafe = sum(1 for _, e, *_ in rows if not e)
    blocked = sum(1 for _, e, py, _, _ in rows if not e and not py)
    print("-" * (w + 30))
    print(f"FULL contract <-> validator agreement: {agree}/{n} ({100*agree//n}%)")
    print(f"release-soundness (Python)           : {blocked}/{unsafe} unsafe blocked")
    print("rules now covered: small-cell, positive-allowlist, aggregate-only,")
    print("                   complement-differencing, PHI keys, PHI text.")
    return 0 if agree == n else 1


if __name__ == "__main__":
    raise SystemExit(main())
