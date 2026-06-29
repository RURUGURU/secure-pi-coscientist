"""Map a public DataAnalysisCard dict to an RDF graph for SHACL validation.

The mapper does ONLY name-based (syntactic) routing -- the same dispatch the
Python validator uses to decide which rule applies to a field. It makes NO
value-safety decision; those are left entirely to the SHACL shapes
(experiments/shapes/release_contract.shacl.ttl). This keeps the equivalence
test honest (the mapper cannot "pre-pass" an unsafe value).
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

from rdflib import BNode, Graph, Literal, Namespace, RDF

# Reuse the contract's OWN syntactic dispatch as the single source of truth.
_SRC = Path(__file__).resolve().parents[2] / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))
from pi_agent.contracts.cards import (  # noqa: E402
    _PUBLIC_TABLE_CATEGORICAL_COLUMNS as CATEGORICAL,
    _PUBLIC_TABLE_NUMERIC_METRIC_COLUMNS as NUMERIC,
    _is_count_metric_name,
)

C = Namespace("https://secure-pi.example/contract#")


def _lit(value: Any) -> Literal:
    # bool is a subclass of int -> Literal(bool) yields xsd:boolean, int -> xsd:integer,
    # float -> xsd:double; everything else is carried as an xsd:string.
    if isinstance(value, (bool, int, float)):
        return Literal(value)
    return Literal(str(value))


def _emit_phi_surface(g: Graph, node, value: Any) -> None:
    """Flatten every dict key and string value onto the card node so SHACL-SPARQL
    can scan for sensitive keys / PHI text (used by the iteration-2 shapes)."""
    if isinstance(value, dict):
        for k, v in value.items():
            g.add((node, C.fieldKey, Literal(str(k))))
            _emit_phi_surface(g, node, v)
    elif isinstance(value, (list, tuple)):
        for v in value:
            _emit_phi_surface(g, node, v)
    elif isinstance(value, str):
        g.add((node, C.textValue, Literal(value)))


def card_to_graph(card: dict[str, Any]) -> Graph:
    g = Graph()
    g.bind("c", C)
    card_node = BNode()
    g.add((card_node, RDF.type, C.DataAnalysisCard))
    _emit_phi_surface(g, card_node, card)

    metrics = card.get("metrics")
    if isinstance(metrics, dict):
        for name, value in metrics.items():
            m = BNode()
            pred = C.countMetric if _is_count_metric_name(str(name)) else C.otherMetric
            g.add((card_node, pred, m))
            g.add((m, C.name, Literal(str(name))))
            g.add((m, C.value, _lit(value)))

    tables = card.get("tables")
    if isinstance(tables, list):
        for table in tables:
            if not isinstance(table, dict):
                continue
            t = BNode()
            g.add((card_node, C.table, t))
            rows = table.get("rows")
            if not isinstance(rows, list):
                continue
            for row in rows:
                if not isinstance(row, dict):
                    continue
                r = BNode()
                g.add((t, C.row, r))
                for col, value in row.items():
                    name = str(col)
                    cell = BNode()
                    if name == "n":
                        g.add((r, C.hasN, cell))
                    elif _is_count_metric_name(name):
                        g.add((r, C.countCell, cell))
                    elif name in CATEGORICAL:
                        g.add((r, C.catCell, cell))
                    elif name in NUMERIC:
                        g.add((r, C.numCell, cell))
                    else:
                        g.add((r, C.otherCell, cell))
                        g.add((cell, C.col, Literal(name)))
                    g.add((cell, C.value, _lit(value)))
    return g
