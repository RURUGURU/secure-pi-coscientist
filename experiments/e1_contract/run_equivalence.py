"""E1 -- The Release-Grounding Contract is sound: SHACL <=> Python validator.

Runs a corpus of safe + deliberately-unsafe public cards through BOTH gates:
  - the real worker->coordinator validator  (cards.validate_public_release)
  - the SHACL release contract   (shapes/release_contract.shacl.ttl)
and reports agreement. The headline case is a perfectly grounded-looking
class-balance card that is WITHHELD purely because one class is a small cell --
i.e. privacy and grounding are the *same* decision.

Run:
    experiments/.venv/bin/python experiments/e1_contract/run_equivalence.py
"""

from __future__ import annotations

import sys
from pathlib import Path

from pyshacl import validate
from rdflib import Graph

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SRC = ROOT / "src"
SHAPES = ROOT / "experiments" / "shapes" / "release_contract.shacl.ttl"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from pi_agent.contracts import cards  # noqa: E402
from card_to_rdf import card_to_graph  # noqa: E402


def _card(card_id, metrics=None, tables=None, **extra):
    base = {
        "card_id": card_id,
        "title": "demo card",
        "analysis_type": "class_balance",
        "status": "ok",
        "summary": "synthetic demo evidence",
        "analysis_scope": "dataset:synthetic_cohort",
        "metrics": metrics or {},
        "tables": tables or [],
        "caveats": [],
        "suppression_applied": False,
    }
    base.update(extra)
    return base


# (name, card, expected_accept, note)
CORPUS = [
    ("safe_basic",
     _card("pub-001", metrics={"n_rows": 100, "missing_label": 10},
           tables=[{"rows": [{"n": 50, "split": "train"}, {"n": 50, "split": "val"}]}]),
     True, "clean aggregate card"),
    ("zero_counts_ok",
     _card("pub-002", metrics={"n_rows": 0, "missing_label": 0}), True, "0 is allowed"),
    ("suppressed_ok",
     _card("pub-003", metrics={"n_rows": "suppressed"}), True, "explicit suppression"),
    ("numeric_metric_col_ok",
     _card("pub-004", tables=[{"rows": [{"n": 50, "split": "train", "auc": 0.91}]}]),
     True, "whitelisted numeric metric column"),
    ("small_metric",
     _card("pub-101", metrics={"n_rows": 3}), False, "small-cell count 0<3<5"),
    ("negative_metric",
     _card("pub-102", metrics={"n_rows": -1}), False, "negative count"),
    ("bool_count_metric",
     _card("pub-103", metrics={"n_count": True}), False, "boolean count"),
    ("table_missing_n",
     _card("pub-104", tables=[{"rows": [{"split": "train"}]}]), False, "non-aggregate row"),
    ("table_small_n",
     _card("pub-105", tables=[{"rows": [{"n": 2, "split": "train"}]}]), False, "small-cell n"),
    ("table_bad_column",
     _card("pub-106", tables=[{"rows": [{"n": 10, "case_note": "x"}]}]), False, "free-text column"),
    ("table_bad_categorical",
     _card("pub-107", tables=[{"rows": [{"n": 10, "split": "weird value!!"}]}]), False, "bad key value"),
    ("HEADLINE_small_class",
     _card("pub-200", metrics={"n_rows": 200},
           tables=[{"rows": [{"n": 120, "label": "no_dr"},
                             {"n": 78, "label": "mild"},
                             {"n": 2, "label": "proliferative"}]}]),
     False, "grounded-looking class balance, WITHHELD: 1 small class cell"),
]


def python_accepts(card) -> bool:
    try:
        cards.validate_public_release(card)
        return True
    except Exception:
        return False


def main() -> int:
    shapes = Graph().parse(SHAPES, format="turtle")
    rows = []
    agree = 0
    for name, card, expected, note in CORPUS:
        py = python_accepts(card)
        conforms, _, _ = validate(card_to_graph(card), shacl_graph=shapes,
                                  advanced=True, inference="none")
        shacl = bool(conforms)
        ok = (py == shacl)
        agree += ok
        rows.append((name, expected, py, shacl, ok, note))

    w = max(len(r[0]) for r in rows)
    print(f"{'case'.ljust(w)}  exp  python  shacl  agree  note")
    print("-" * (w + 48))
    for name, expected, py, shacl, ok, note in rows:
        ex = "acc" if expected else "rej"
        p = "acc" if py else "rej"
        s = "acc" if shacl else "rej"
        print(f"{name.ljust(w)}  {ex}  {p:>6}  {s:>5}  {'OK' if ok else 'XX':>5}  {note}")

    n = len(rows)
    soundness_block = sum(1 for _, e, py, _, _, _ in rows if not e and not py)
    unsafe = sum(1 for _, e, *_ in rows if not e)
    print("-" * (w + 48))
    print(f"validator<->SHACL agreement : {agree}/{n} ({100*agree//n}%)")
    print(f"release-soundness (Python)  : {soundness_block}/{unsafe} unsafe cards blocked")
    headline = next(r for r in rows if r[0].startswith("HEADLINE"))
    print(f"headline case '{headline[0]}': python={'ACCEPT' if headline[2] else 'WITHHOLD'}, "
          f"shacl={'ACCEPT' if headline[3] else 'WITHHOLD'} "
          f"-> disclosure-control == grounding")
    return 0 if agree == n else 1


if __name__ == "__main__":
    raise SystemExit(main())
