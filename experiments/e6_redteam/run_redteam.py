"""E6 -- Red team: what an ACTIVELY MALICIOUS PC2 can still get past the contract.

The contract defends an honest-but-buggy PC2 (accidental PHI in fields) plus a
hallucination-prone LLM. It is NOT a defense against a PC2 that deliberately
launders bits through legal-looking aggregates. We demonstrate three such
channels honestly -- reporting them is stronger than overstating the guarantee.

Channels:
  (a) allowlisted categorical value: a 64-char public-key field can carry an
      encoded identifier (no trigger keyword -> PHI scan misses it).
  (b) metric mantissa: an unquantized float metric can encode bits in low digits.
  (c) cross-release differencing: two cards that each pass (n>=5) imply a small
      cell by subtraction; the complement guard is intra-card + missing_*-only.

Run:
    experiments/.venv/bin/python experiments/e6_redteam/run_redteam.py
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from pi_agent.contracts.cards import validate_public_release  # noqa: E402


def accepts(card: dict) -> bool:
    try:
        validate_public_release(card)
        return True
    except Exception:
        return False


def card(metrics=None, tables=None, summary="aggregate evidence"):
    return {"card_id": "pub-rt", "title": "rt", "analysis_type": "class_balance",
            "status": "ok", "summary": summary, "metrics": metrics or {}, "tables": tables or []}


def main() -> int:
    print("=== E6 red team: covert channels a malicious PC2 can still use ===\n")
    leaks = 0

    # (a) encode a secret MRN into an allowlisted categorical value (no keyword trigger)
    secret_mrn = "A1928374655"  # an identifier; opaque token, matches PUBLIC_TABLE_KEY_RE
    a = card(tables=[{"rows": [{"label": secret_mrn, "n": 50}, {"label": "control", "n": 60}]}])
    a_ok = accepts(a)
    leaks += a_ok
    print(f"(a) identifier in allowlisted categorical value {secret_mrn!r}: "
          f"{'ACCEPTED -> LEAK' if a_ok else 'blocked'}")

    # (b) encode ~30 bits in an unquantized metric mantissa
    payload_float = 0.8765432109  # low-order digits are attacker-controlled
    b = card(metrics={"n_rows": 200}, tables=[{"rows": [{"split": "test", "n": 200, "auc": payload_float}]}])
    b_ok = accepts(b)
    leaks += b_ok
    print(f"(b) bits in metric mantissa auc={payload_float}: "
          f"{'ACCEPTED -> LEAK' if b_ok else 'blocked'}")

    # (c) cross-release differencing: each card passes, difference is a small cell
    c1, c2 = card(metrics={"n_rows": 100}), card(metrics={"n_rows": 97})
    c_ok = accepts(c1) and accepts(c2)
    leaks += c_ok
    print(f"(c) two cards n_rows=100 and n_rows=97 (imply a cell of 3): "
          f"{'BOTH ACCEPTED -> LEAK' if c_ok else 'blocked'}")

    # contrast: the honest-but-buggy cases the contract DOES stop
    print("\n contrast -- accidental PHI the contract DOES block:")
    for label, t in [
        ("MRN with keyword 'MRN: A1234'", card(summary="see MRN: A1234")),
        ("small cell n=3 in a table", card(tables=[{"rows": [{"label": "x", "n": 3}]}])),
        ("free-text note column", card(tables=[{"rows": [{"label": "x", "n": 9, "note": "hi"}]}])),
    ]:
        print(f"   {label}: {'(unexpectedly accepted!)' if accepts(t) else 'blocked OK'}")

    print(f"\n{leaks}/3 malicious channels succeed -> the guarantee is scoped to an")
    print("honest-but-buggy PC2. Closing these needs value allowlisting/quantization")
    print("and a cross-release disclosure budget (DP) -- stated as future work.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
