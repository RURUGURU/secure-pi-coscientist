"""Generate the paper's data figures (vector PDF) into poster/template/figures/.

All plots are saved as PDF (vector) so they stay crisp at any zoom; the
architecture figure (Fig. 1) is native TikZ inside main.tex. Figures:
  latency.pdf   - E2: closed-world vs OWL-DL call (log-log)
  coverage.pdf  - D : grounding coverage vs dataset size
  ablation.pdf  - E7: per-rule ablation heatmap (clean diagonal)
  modeleval.pdf - E4 ROC (+bootstrap CI band) | E1 fuzz reason buckets

Run:
    experiments/.venv/bin/python experiments/figures/make_figures.py
"""

from __future__ import annotations

import sys
import time
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.colors import ListedColormap
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src"
OUT = ROOT / "poster" / "template" / "figures"
OUT.mkdir(parents=True, exist_ok=True)
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))
from pi_agent.addons.data_common import safe_count_table  # noqa: E402

NPZ = ROOT / "data" / "raw" / "retinamnist" / "retinamnist.npz"


def coverage_figure() -> None:
    # Same computation as cd_audit/run_audit.py (seed/N-list/T) -> matches Table 4.
    rng = np.random.default_rng(0)
    K, T = 8, 400
    alpha = np.full(K, 0.5)
    Ns = [20, 50, 100, 200, 500, 1000, 5000]
    cov = []
    for N in Ns:
        released = 0
        for _ in range(T):
            p = rng.dirichlet(alpha)
            draw = rng.multinomial(N, p)
            counts = {f"c{k}": int(draw[k]) for k in range(K) if draw[k] > 0}
            _, suppressed = safe_count_table(counts, "label")
            released += int(not suppressed)
        cov.append(100.0 * released / T)
    fig, ax = plt.subplots(figsize=(3.4, 2.5))
    ax.plot(Ns, cov, "o-", color="#1f77b4", lw=2, ms=5)
    ax.set_xscale("log")
    ax.set_xlabel("dataset size $N$ (log)")
    ax.set_ylabel("evidence tables citable (%)")
    ax.set_ylim(0, 100)
    ax.grid(True, which="both", ls=":", alpha=0.5)
    ax.set_title("Grounding coverage vs. suppression", fontsize=9)
    fig.tight_layout()
    fig.savefig(OUT / "coverage.pdf")
    plt.close(fig)
    print("coverage.pdf", [round(c, 1) for c in cov])


def latency_figure() -> None:
    Ns = [10, 100, 1000, 5000]
    cw_us = []
    for n in Ns:
        released = {f"card_{i}" for i in range(n)}
        cited = [f"card_{i}" for i in range(min(3, n))]
        t0 = time.perf_counter()
        for _ in range(20000):
            all(r in released for r in cited)
        cw_us.append((time.perf_counter() - t0) / 20000 * 1e6)
    # representative best-of-3 HermiT totals (machine-dependent); floor ~214 ms
    dl_us = [218e3, 246e3, 340e3, 722e3]
    floor_us = 214e3
    fig, ax = plt.subplots(figsize=(3.4, 2.5))
    ax.plot(Ns, dl_us, "s-", color="#d62728", lw=2, ms=5, label="OWL-DL reasoner call (HermiT)")
    ax.axhline(floor_us, color="#d62728", ls="--", lw=1, alpha=0.6, label="JVM startup floor")
    ax.plot(Ns, cw_us, "o-", color="#2ca02c", lw=2, ms=5, label="closed-world (ours)")
    ax.set_xscale("log"); ax.set_yscale("log")
    ax.set_xlabel("released evidence nodes (log)")
    ax.set_ylabel("per-check latency ($\\mu$s, log)")
    ax.grid(True, which="both", ls=":", alpha=0.5)
    ax.legend(fontsize=6.5, loc="center right")
    ax.set_title("Admissibility: set membership vs a DL call", fontsize=9)
    fig.tight_layout()
    fig.savefig(OUT / "latency.pdf")
    plt.close(fig)
    print("latency.pdf cw_us=", [round(x, 3) for x in cw_us])


def ablation_figure() -> None:
    # From e7_ablation/run_ablation.py: 0=block, 1=LEAK, 2=pass.
    cols = ["none", "structural", "complement", "phi-key", "phi-text"]
    rows = ["small_cell", "unexpected_col", "non_aggregate", "complement", "phi_key", "phi_text", "safe"]
    B, L, P = 0, 1, 2
    M = [
        [B, L, B, B, B],   # small_cell (structural)
        [B, L, B, B, B],   # unexpected_col (structural)
        [B, L, B, B, B],   # non_aggregate (structural)
        [B, B, L, B, B],   # complement
        [B, B, B, L, B],   # phi_key
        [B, B, B, B, L],   # phi_text
        [P, P, P, P, P],   # safe
    ]
    M = np.array(M)
    cmap = ListedColormap(["#2ca02c", "#d62728", "#c7c7c7"])  # block, LEAK, pass
    fig, ax = plt.subplots(figsize=(4.2, 3.0))
    ax.imshow(M, cmap=cmap, vmin=0, vmax=2, aspect="auto")
    ax.set_xticks(range(len(cols))); ax.set_xticklabels(cols, rotation=25, ha="right", fontsize=7.5)
    ax.set_yticks(range(len(rows))); ax.set_yticklabels(rows, fontsize=7.5)
    ax.set_xlabel("rule group removed", fontsize=8)
    for i in range(len(rows)):
        for j in range(len(cols)):
            txt = {B: "block", L: "LEAK", P: "pass"}[M[i, j]]
            ax.text(j, i, txt, ha="center", va="center", fontsize=6.5,
                    color="white" if M[i, j] != P else "black")
    ax.set_title("E7: red = leaks when that rule is dropped", fontsize=8.5)
    fig.tight_layout()
    fig.savefig(OUT / "ablation.pdf")
    plt.close(fig)
    print("ablation.pdf written")


def modeleval_figure() -> None:
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import roc_auc_score, roc_curve
    from sklearn.preprocessing import StandardScaler
    d = np.load(NPZ)
    def flat(x): return x.reshape(x.shape[0], -1).astype(np.float32) / 255.0
    Xtr, ytr = flat(d["train_images"]), (d["train_labels"].ravel() >= 2).astype(int)
    Xte, yte = flat(d["test_images"]), (d["test_labels"].ravel() >= 2).astype(int)
    sc = StandardScaler().fit(Xtr)
    clf = LogisticRegression(max_iter=2000, C=0.1).fit(sc.transform(Xtr), ytr)
    proba = clf.predict_proba(sc.transform(Xte))[:, 1]
    fpr, tpr, _ = roc_curve(yte, proba)
    auc = roc_auc_score(yte, proba)
    grid = np.linspace(0, 1, 100)
    rng = np.random.default_rng(0)
    boot = []
    for _ in range(500):
        idx = rng.integers(0, len(yte), len(yte))
        if len(np.unique(yte[idx])) < 2:
            continue
        f, t, _ = roc_curve(yte[idx], proba[idx])
        boot.append(np.interp(grid, f, t))
    boot = np.array(boot)
    lo, hi = np.percentile(boot, 2.5, axis=0), np.percentile(boot, 97.5, axis=0)

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(7.0, 2.7))
    ax1.plot([0, 1], [0, 1], ls=":", color="gray", lw=1)
    ax1.fill_between(grid, lo, hi, color="#1f77b4", alpha=0.2, label="95% CI")
    ax1.plot(fpr, tpr, color="#1f77b4", lw=2, label=f"ROC (AUC={auc:.2f})")
    ax1.set_xlabel("false positive rate"); ax1.set_ylabel("true positive rate")
    ax1.set_title("E4: referable-DR ROC (illustrative)", fontsize=9)
    ax1.legend(fontsize=7, loc="lower right"); ax1.grid(True, ls=":", alpha=0.5)

    # E1 fuzz reason distribution (representative, 10x1000 multi-seed run)
    labels = ["accept", "small-\ncell", "PHI /\ncompl.", "type\nerr.", "struct.\nother"]
    vals = [9, 19, 57, 10, 5]
    colors = ["#2ca02c", "#ff7f0e", "#d62728", "#9467bd", "#8c564b"]
    ax2.bar(labels, vals, color=colors, width=0.7)
    ax2.set_ylabel("% of random cards")
    ax2.set_title("E1: fuzz reason coverage (0 false-accepts)", fontsize=9)
    ax2.tick_params(axis="x", labelsize=7.5)
    ax2.grid(True, axis="y", ls=":", alpha=0.5)
    for i, v in enumerate(vals):
        ax2.text(i, v + 1, f"{v}%", ha="center", fontsize=7)
    ax2.set_ylim(0, 65)
    fig.tight_layout()
    fig.savefig(OUT / "modeleval.pdf")
    plt.close(fig)
    print(f"modeleval.pdf (AUC={auc:.3f})")


if __name__ == "__main__":
    coverage_figure()
    latency_figure()
    ablation_figure()
    modeleval_figure()
