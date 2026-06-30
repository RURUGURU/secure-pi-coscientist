"""E4 -- End-to-end: train a real model on RetinaMNIST, emit evidence cards,
gate them through the production Release-Grounding Contract.

This is the "learning" leg: The worker trains a classifier on private images, measures
it, and emits ONLY aggregate public cards (class balance, split-leakage, AUC,
per-grade subgroup accuracy). Every card is built with the repo's own
suppression helper (safe_count_table) and then must pass the real
cards.validate_public_release() before it could cross worker->coordinator.

Run:
    experiments/.venv/bin/python experiments/e4_pipeline/run_training_pipeline.py
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import accuracy_score, roc_auc_score
from sklearn.preprocessing import StandardScaler

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from pi_agent.addons.data_common import safe_count_table, safe_count_metric  # noqa: E402
from pi_agent.contracts.cards import validate_public_release  # noqa: E402

NPZ = ROOT / "data" / "raw" / "retinamnist" / "retinamnist.npz"
REFERABLE_GRADE = 2  # DR grade >= 2 (moderate+) = referable


def load():
    d = np.load(NPZ)
    def flat(x):
        return x.reshape(x.shape[0], -1).astype(np.float32) / 255.0
    return (
        flat(d["train_images"]), d["train_labels"].ravel().astype(int),
        flat(d["val_images"]), d["val_labels"].ravel().astype(int),
        flat(d["test_images"]), d["test_labels"].ravel().astype(int),
    )


def gate(name: str, card: dict) -> bool:
    try:
        validate_public_release(card)
        print(f"  [PASS] {name}")
        return True
    except Exception as exc:  # noqa: BLE001
        print(f"  [BLOCK] {name}: {exc}")
        return False


def make_card(card_id, analysis_type, summary, metrics=None, tables=None):
    return {
        "card_id": card_id, "title": analysis_type, "analysis_type": analysis_type,
        "status": "ok", "summary": summary,
        "metrics": metrics or {}, "tables": tables or [],
    }


def main() -> int:
    Xtr, ytr, Xva, yva, Xte, yte = load()
    print(f"RetinaMNIST: train={len(ytr)} val={len(yva)} test={len(yte)}  (5 DR grades)\n")

    cards: list[tuple[str, dict]] = []

    # --- 1) class-balance cards per split (suppression handled by safe_count_table) ---
    print("=== evidence cards ===")
    for split, y in (("train", ytr), ("val", yva), ("test", yte)):
        counts = {f"grade_{k}": int((y == k).sum()) for k in range(5) if (y == k).sum() > 0}
        rows, suppressed = safe_count_table(counts, "label")
        card = make_card(f"pub-balance-{split}", "class_balance",
                         f"RetinaMNIST {split} class balance (suppressed={suppressed})",
                         metrics={"n_rows": int(len(y))}, tables=[{"rows": rows}])
        cards.append((f"class_balance/{split} raw={counts}", card))

    # --- 2) split-leakage card (real check: identical images across splits) ---
    def hashes(X):
        return {hash(row.tobytes()) for row in X}
    htr, hva, hte = hashes(Xtr), hashes(Xva), hashes(Xte)
    leak = len(htr & hva) + len(htr & hte) + len(hva & hte)
    print(f"split-leakage: {leak} duplicate images across train/val/test")
    leak_card = make_card("pub-leakage", "split_leakage",
                          "cross-split duplicate images",
                          metrics={"n_duplicates": safe_count_metric(leak), "n_rows": len(ytr) + len(yva) + len(yte)})
    cards.append(("split_leakage", leak_card))

    # --- 3) train a real model; referable-DR AUC ---
    ytr_b, yte_b = (ytr >= REFERABLE_GRADE).astype(int), (yte >= REFERABLE_GRADE).astype(int)
    scaler = StandardScaler().fit(Xtr)
    clf = LogisticRegression(max_iter=2000, C=0.1).fit(scaler.transform(Xtr), ytr_b)
    proba = clf.predict_proba(scaler.transform(Xte))[:, 1]
    pred = (proba >= 0.5).astype(int)
    auc = float(roc_auc_score(yte_b, proba))
    acc = float(accuracy_score(yte_b, pred))
    prevalence = float(yte_b.mean())
    majority_acc = float(max(prevalence, 1 - prevalence))  # always-predict-majority baseline
    # bootstrap 95% CI for AUC (1000 resamples of the test set)
    rng = np.random.default_rng(0)
    boots = []
    for _ in range(1000):
        idx = rng.integers(0, len(yte_b), len(yte_b))
        if len(np.unique(yte_b[idx])) < 2:
            continue
        boots.append(roc_auc_score(yte_b[idx], proba[idx]))
    lo, hi = (float(np.percentile(boots, 2.5)), float(np.percentile(boots, 97.5))) if boots else (auc, auc)
    print(f"\n=== model: referable-DR (grade>={REFERABLE_GRADE}) ===")
    print(f"test n={len(yte_b)}  positive prevalence={prevalence:.2f}")
    print(f"AUC={auc:.2f} (95% CI {lo:.2f}-{hi:.2f})  accuracy={acc:.2f}  "
          f"majority-baseline acc={majority_acc:.2f}")
    print("(LogisticRegression on raw 28x28 pixels -- an illustrative stand-in;")
    print(" the contract, not the model, is the contribution.)")
    model_card = make_card("pub-model", "metric_analysis",
                           "referable-DR logistic-regression performance",
                           metrics={"n_test": int(len(yte)), "auc": round(auc, 3), "accuracy": round(acc, 3)})
    cards.append(("model_metrics", model_card))

    # --- 4) per-grade subgroup accuracy table (small grades suppressed) ---
    rows = []
    suppressed_grades = []
    for k in range(5):
        idx = yte == k
        n = int(idx.sum())
        if n < 5:
            suppressed_grades.append((k, n))
            continue
        sub_acc = float(accuracy_score(yte_b[idx], pred[idx]))
        rows.append({"subgroup": f"grade_{k}", "n": n, "accuracy": round(sub_acc, 3)})
    subgroup_card = make_card("pub-subgroup", "subgroup_metrics",
                              f"per-grade referable accuracy (suppressed small grades={suppressed_grades})",
                              tables=[{"rows": rows}])
    cards.append((f"subgroup_metrics (suppressed={suppressed_grades})", subgroup_card))

    # --- 5) error-analysis card: per-grade misclassification counts (REAL small cells) ---
    err_counts = {f"grade_{k}": int((pred[yte == k] != yte_b[yte == k]).sum())
                  for k in range(5) if (yte == k).sum() > 0}
    err_rows, err_suppressed = safe_count_table(err_counts, "error_type")
    print(f"\nper-grade error counts (real model): {err_counts}  -> suppressed={err_suppressed}")
    err_card = make_card("pub-errors", "error_analysis",
                         f"per-grade misclassifications (suppressed={err_suppressed})",
                         metrics={"n_rows": int(len(yte))}, tables=[{"rows": err_rows}])
    cards.append((f"error_analysis raw={err_counts}", err_card))

    # --- gate every card through the production contract ---
    print("\n=== Release-Grounding Contract gate (real model output) ===")
    passed = sum(gate(name, card) for name, card in cards)
    print(f"\n{passed}/{len(cards)} real evidence cards are release-admissible (= citable).")
    if err_suppressed:
        print("note: the error-analysis table hit a REAL small cell and was suppressed"
              " all-or-nothing by the production safe_count_table before release.")

    # --- small-cohort demonstration: a small clinical site DOES produce small cells ---
    print("\n=== small-cohort demo (e.g. a small clinical site, n=40 sampled from test) ===")
    rng = np.random.default_rng(0)
    idx = rng.choice(len(yte), size=40, replace=False)
    cohort = {f"grade_{k}": int((yte[idx] == k).sum()) for k in range(5) if (yte[idx] == k).sum() > 0}
    safe_rows, cohort_suppressed = safe_count_table(cohort, "label")
    print(f"  cohort per-grade counts: {cohort}")
    print(f"  safe_count_table -> suppressed={cohort_suppressed} (all-or-nothing)")
    raw_card = make_card("pub-cohort-raw", "class_balance", "raw small-cohort balance",
                         tables=[{"rows": [{"label": k, "n": v} for k, v in cohort.items()]}])
    safe_card = make_card("pub-cohort-safe", "class_balance", "suppressed small-cohort balance",
                          metrics={"n_rows": 40}, tables=[{"rows": safe_rows}])
    has_small = any(0 < v < 5 for v in cohort.values())
    raw_blocked = not gate("cohort_raw (unsuppressed)", raw_card)
    safe_pass = gate("cohort_safe (suppressed)", safe_card)
    print(f"  small cell present: {has_small} | raw BLOCKED by contract: {raw_blocked} | suppressed card PASSES: {safe_pass}")

    return 0 if passed == len(cards) else 1


if __name__ == "__main__":
    raise SystemExit(main())
