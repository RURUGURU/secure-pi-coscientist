"""C/D -- Auditable certificate: content-addressed cards + coverage-vs-suppression.

Option C (content-addressed evidence): hash each release-validated public card
(reusing the production primitives approval._stable_json + _sha256_hex). A third
party re-verifies "release-safe AND grounded" offline by (a) recomputing the
content hash and (b) re-running the release validator. Any 1-cell tamper is
caught by the hash; a tamper that creates a small cell is ALSO caught by
re-validation.

Option D (coverage-vs-suppression): the production suppression is all-or-nothing
per table -- safe_count_table suppresses EVERY exact group count if ANY group is
a small cell (to block complement/differencing). So grounding coverage (fraction
of evidence tables that stay citable) drops steeply with small-cell prevalence.
We sweep the dataset size N (smaller N -> more small cells -> more suppression)
and plot the curve.

Run:
    experiments/.venv/bin/python experiments/cd_audit/run_audit.py
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from pi_agent.addons.data_common import safe_count_table  # noqa: E402
from pi_agent.contracts.cards import validate_public_release  # noqa: E402
from pi_agent.goals.approval import _sha256_hex, _stable_json  # noqa: E402


def content_id(public_dict: dict) -> str:
    return "sha256:" + _sha256_hex(_stable_json(public_dict))


def make_card(i: int, counts: dict[str, int]) -> dict:
    rows, _ = safe_count_table(counts, "label")
    return {
        "card_id": f"pub-card-{i:04d}",
        "title": "class balance",
        "analysis_type": "class_balance",
        "status": "ok",
        "summary": f"synthetic class balance {i}",
        "metrics": {"n_rows": int(sum(counts.values()))},
        "tables": [{"rows": rows}],
    }


def option_c() -> bool:
    print("=== C: content-addressed evidence + tamper detection ===")
    cards = []
    for i in range(200):
        counts = {f"class_{k}": int(10 + i % 40 + k) for k in range(5)}  # all >= 5
        card = make_card(i, counts)
        validate_public_release(card)  # release-safe
        cards.append(card)
    manifest = {content_id(c): c for c in cards}

    # (a) offline replay on untampered bundle: hash matches AND re-validates
    replay_ok = 0
    for cid, c in manifest.items():
        try:
            validate_public_release(c)
            if content_id(c) == cid:
                replay_ok += 1
        except Exception:
            pass
    print(f"offline replay (hash match + re-validate): {replay_ok}/{len(manifest)}")

    # (b) 1-cell tamper -> hash mismatch
    hash_caught = 0
    for cid, c in manifest.items():
        t = _deep_copy(c)
        t["tables"][0]["rows"][0]["n"] = int(t["tables"][0]["rows"][0]["n"]) + 1
        if content_id(t) != cid:
            hash_caught += 1
    print(f"1-cell tamper caught by content hash      : {hash_caught}/{len(manifest)}")

    # (c) tamper that injects a small cell -> caught by RE-VALIDATION too
    val_caught = 0
    for c in cards:
        t = _deep_copy(c)
        t["tables"][0]["rows"][0]["n"] = 2  # small cell
        try:
            validate_public_release(t)
        except Exception:
            val_caught += 1
    print(f"small-cell tamper caught by re-validation : {val_caught}/{len(cards)}")
    return replay_ok == len(manifest) and hash_caught == len(manifest) and val_caught == len(cards)


def _deep_copy(card: dict) -> dict:
    import copy
    return copy.deepcopy(card)


def option_d() -> None:
    print("\n=== D: coverage-vs-suppression (all-or-nothing per table) ===")
    print("8 classes, skewed Dirichlet; T=400 tables per N; coverage = tables released in full")
    rng = np.random.default_rng(0)
    K, T = 8, 400
    alpha = np.full(K, 0.5)  # skewed -> some rare classes
    print(f"{'N':>6}  {'P(min<5)':>9}  {'coverage':>9}  {'cell_cov':>9}")
    for N in (20, 50, 100, 200, 500, 1000, 5000):
        released = small = 0
        cells_total = cells_released = 0
        for _ in range(T):
            p = rng.dirichlet(alpha)
            draw = rng.multinomial(N, p)
            counts = {f"class_{k}": int(draw[k]) for k in range(K) if draw[k] > 0}
            cells_total += len(counts)
            _, suppressed = safe_count_table(counts, "label")
            if suppressed:
                small += 1
            else:
                released += 1
                cells_released += len(counts)
        print(f"{N:>6}  {small/T:>9.2%}  {released/T:>9.2%}  {cells_released/max(cells_total,1):>9.2%}")
    print("interpretation: one rare class suppresses the WHOLE table -> coverage")
    print("rises steeply with N (more data -> fewer small cells -> more citable evidence).")


def main() -> int:
    ok = option_c()
    option_d()
    print("\nC: content hash = portable 'release-safe AND grounded' certificate.")
    print("D: complement-differencing protection couples grounding coverage to data size.")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
