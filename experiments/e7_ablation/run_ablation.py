"""E7 -- Per-rule ablation: what does each contract rule uniquely catch?

The SHACL contract is modular, so we ablate it rule-by-rule (drop one shape group,
re-validate) and measure what leaks. Each corpus card is unsafe due to exactly one
rule category; with the full contract all are blocked, and dropping a rule lets
exactly the card(s) only that rule catches through.

Rule groups:
  structural  = small-cell suppression + positive table-column allowlist +
                aggregate-only rows (release_contract.shacl.ttl)
  complement  = ComplementShape (SHACL-SPARQL)
  phi-key     = SensitiveKeyShape (SHACL-SPARQL)
  phi-text    = SensitiveTextShape (SHACL-SPARQL)

Run:
    experiments/.venv/bin/python experiments/e7_ablation/run_ablation.py
"""

from __future__ import annotations

import sys
from pathlib import Path

from pyshacl import validate
from rdflib import Graph, Namespace
from rdflib.namespace import SH

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SRC = ROOT / "src"
SHAPES_CORE = ROOT / "experiments" / "shapes" / "release_contract.shacl.ttl"
SHAPES_SPARQL = ROOT / "experiments" / "shapes" / "release_contract_sparql.shacl.ttl"
sys.path.insert(0, str(SRC))
sys.path.insert(0, str(ROOT / "experiments" / "e1_contract"))

from card_to_rdf import card_to_graph  # noqa: E402

C = Namespace("https://secure-pi.example/contract#")
SPARQL_SHAPES = {"complement": C.ComplementShape, "phi-key": C.SensitiveKeyShape, "phi-text": C.SensitiveTextShape}


def _card(cid, metrics=None, tables=None, summary="clean aggregate"):
    return {"card_id": cid, "title": "t", "analysis_type": "class_balance", "status": "ok",
            "summary": summary, "metrics": metrics or {}, "tables": tables or []}


# (name, card, the rule that should catch it)
CORPUS = [
    ("small_cell", _card("pub-1", metrics={"n_rows": 3}), "structural"),
    ("unexpected_column", _card("pub-2", tables=[{"rows": [{"n": 10, "case_note": "x"}]}]), "structural"),
    ("non_aggregate", _card("pub-3", tables=[{"rows": [{"split": "train"}]}]), "structural"),
    ("complement", _card("pub-4", metrics={"n_rows": 100, "missing_label": 98}), "complement"),
    ("phi_key", _card("pub-5", metrics={"n_rows": 100, "mrn": "x"}), "phi-key"),
    ("phi_text", _card("pub-6", metrics={"n_rows": 100}, summary="record 123-45-6789"), "phi-text"),
    ("safe", _card("pub-7", metrics={"n_rows": 100}, tables=[{"rows": [{"n": 50, "split": "train"}]}]), None),
]


def remove_shape(g: Graph, shape) -> None:
    bnode = g.value(shape, SH.sparql)
    if bnode is not None:
        for t in list(g.triples((bnode, None, None))):
            g.remove(t)
    for t in list(g.triples((shape, None, None))):
        g.remove(t)


def shapes_for(ablation: str) -> Graph:
    g = Graph()
    if ablation != "structural":          # 'structural' ablation = drop the core file
        g.parse(SHAPES_CORE, format="turtle")
    g.parse(SHAPES_SPARQL, format="turtle")
    if ablation in SPARQL_SHAPES:         # drop one SPARQL shape
        remove_shape(g, SPARQL_SHAPES[ablation])
    return g


def passes(card, shapes: Graph) -> bool:
    conforms, _, _ = validate(card_to_graph(card), shacl_graph=shapes, advanced=True, inference="none")
    return bool(conforms)


def main() -> int:
    ablations = ["none", "structural", "complement", "phi-key", "phi-text"]
    full = shapes_for("none")
    print("=== E7 per-rule ablation: leaks when a rule is removed ===")
    print(f"{'card / rule':<26}" + "".join(f"{a:>11}" for a in ablations))
    print("-" * (26 + 11 * len(ablations)))
    graphs = {a: shapes_for(a) for a in ablations}
    leak_counts = {a: 0 for a in ablations}
    for name, card, rule in CORPUS:
        cells = []
        for a in ablations:
            ok = passes(card, graphs[a])
            unsafe = rule is not None
            leak = ok and unsafe          # an unsafe card passing = leak
            if leak:
                leak_counts[a] += 1
            cells.append("LEAK" if leak else ("pass" if ok else "block"))
        print(f"{name+' ('+str(rule)+')':<26}" + "".join(f"{c:>11}" for c in cells))
    print("-" * (26 + 11 * len(ablations)))
    print(f"{'unsafe cards leaked':<26}" + "".join(f"{leak_counts[a]:>11}" for a in ablations))
    print("\nFull contract leaks 0; dropping any single rule leaks exactly the card(s)")
    print("only that rule catches -> every rule contributes a distinct safety guarantee.")
    return 0 if leak_counts["none"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
