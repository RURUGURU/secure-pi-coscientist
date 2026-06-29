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
from matplotlib.patches import Patch
import numpy as np

# Publication-quality, consistent with the paper (serif/Times-like).
plt.rcParams.update({
    "font.family": "serif",
    "mathtext.fontset": "dejavuserif",
    "font.size": 9,
    "axes.titlesize": 10,
    "axes.titleweight": "bold",
    "axes.labelsize": 9,
    "axes.linewidth": 0.8,
    "axes.spines.top": False,
    "axes.spines.right": False,
    "xtick.labelsize": 8,
    "ytick.labelsize": 8,
    "legend.fontsize": 7.5,
    "legend.frameon": True,
    "legend.framealpha": 0.9,
    "figure.facecolor": "white",
    "savefig.bbox": "tight",
    "savefig.pad_inches": 0.03,
})
GREEN, RED, BLUE, GRAY = "#2E8B57", "#C0392B", "#2C6FB5", "#BFC4C9"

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
    fig, ax = plt.subplots(figsize=(3.5, 2.6))
    ax.plot(Ns, cov, "o-", color=BLUE, lw=2.2, ms=5)
    ax.set_xscale("log")
    ax.set_xlabel("dataset size $N$ (log)")
    ax.set_ylabel("evidence tables citable (%)")
    ax.set_ylim(0, 100)
    ax.grid(True, which="both", ls=":", alpha=0.45)
    ax.set_title("Grounding coverage vs. suppression")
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
    fig, ax = plt.subplots(figsize=(3.5, 2.6))
    ax.plot(Ns, dl_us, "s-", color=RED, lw=2.2, ms=5, label="OWL-DL reasoner call (HermiT)")
    ax.axhline(floor_us, color=RED, ls="--", lw=1, alpha=0.55, label="JVM startup floor")
    ax.plot(Ns, cw_us, "o-", color=GREEN, lw=2.2, ms=5, label="closed-world (ours)")
    ax.set_xscale("log"); ax.set_yscale("log")
    ax.set_xlabel("released evidence nodes (log)")
    ax.set_ylabel("per-check latency ($\\mu$s, log)")
    ax.grid(True, which="both", ls=":", alpha=0.45)
    ax.legend(loc="center right")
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
    cmap = ListedColormap([GREEN, RED, GRAY])  # 0 block, 1 LEAK, 2 pass
    fig, ax = plt.subplots(figsize=(4.4, 3.1))
    ax.imshow(M, cmap=cmap, vmin=0, vmax=2, aspect="auto")
    ax.set_xticks(range(len(cols))); ax.set_xticklabels(cols, rotation=20, ha="right")
    ax.set_yticks(range(len(rows))); ax.set_yticklabels(rows)
    ax.set_xlabel("rule group removed")
    # clean white grid between cells
    ax.set_xticks(np.arange(-.5, len(cols), 1), minor=True)
    ax.set_yticks(np.arange(-.5, len(rows), 1), minor=True)
    ax.grid(which="minor", color="white", lw=2)
    ax.tick_params(which="minor", length=0)
    ax.tick_params(which="major", length=0)
    for sp in ax.spines.values():
        sp.set_visible(False)
    for i in range(len(rows)):                       # mark only the danger cells
        for j in range(len(cols)):
            if M[i, j] == L:
                ax.text(j, i, "LEAK", ha="center", va="center", fontsize=7,
                        color="white", fontweight="bold")
    ax.set_title("E7: per-rule ablation", pad=18)
    ax.legend(handles=[Patch(facecolor=GREEN, label="blocked (safe)"),
                       Patch(facecolor=RED, label="LEAK"),
                       Patch(facecolor=GRAY, label="safe card passes")],
              ncol=3, loc="lower center", bbox_to_anchor=(0.5, 1.005),
              frameon=False, handlelength=1.0, columnspacing=1.0, fontsize=7)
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

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(7.2, 2.8))
    ax1.plot([0, 1], [0, 1], ls=":", color="0.6", lw=1)
    ax1.fill_between(grid, lo, hi, color=BLUE, alpha=0.18, label="95% CI")
    ax1.plot(fpr, tpr, color=BLUE, lw=2.2, label=f"ROC (AUC = {auc:.2f})")
    ax1.set_xlim(0, 1); ax1.set_ylim(0, 1)
    ax1.set_xlabel("false positive rate"); ax1.set_ylabel("true positive rate")
    ax1.set_title("E4: referable-DR ROC (illustrative)")
    ax1.legend(loc="lower right"); ax1.grid(True, ls=":", alpha=0.45)

    # E1 fuzz reason distribution (representative, 10x1000 multi-seed run)
    labels = ["accept", "small-\ncell", "PHI /\ncompl.", "type\nerr.", "struct.\nother"]
    vals = [9, 19, 57, 10, 5]
    colors = [GREEN, "#E08E0B", RED, "#7E57C2", GRAY]
    ax2.bar(labels, vals, color=colors, width=0.72, edgecolor="white", linewidth=0.6)
    ax2.set_ylabel("% of random cards")
    ax2.set_title("E1: fuzz reason coverage")
    ax2.grid(True, axis="y", ls=":", alpha=0.45)
    for i, v in enumerate(vals):
        ax2.text(i, v + 1.2, f"{v}%", ha="center", fontsize=7.5)
    ax2.set_ylim(0, 70)
    ax2.text(-0.42, 30, "0 false-accepts\n(never under-blocks)", ha="left", va="center",
             fontsize=7.5, color=GREEN, fontweight="bold")
    fig.tight_layout()
    fig.savefig(OUT / "modeleval.pdf")
    plt.close(fig)
    print(f"modeleval.pdf (AUC={auc:.3f})")


def leakage_figure() -> None:
    import json
    data = json.loads((ROOT / "experiments" / "e8_leakage" / "leakage_sweep.json").read_text())
    sweep, cfg, M = data["sweep"], data["configs_tau5"], data["M"]
    taus = [r["tau"] for r in sweep]
    leak_A = [r["leak_A"] for r in sweep]
    leak_B = [r["leak_B"] for r in sweep]
    cov_B = [r["cov_B"] for r in sweep]

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(7.2, 2.8))
    # Left: differencing leakage vs policy threshold tau
    ax1.plot(taus, leak_A, "s-", color=RED, lw=2.2, ms=4, label="per-card (SHACL-only)")
    ax1.plot(taus, leak_B, "o-", color=GREEN, lw=2.4, ms=4, label="ledger gate (ours)")
    ax1.set_xlabel("policy threshold $\\tau$")
    ax1.set_ylabel("small cells recovered")
    ax1.set_title("Differencing leakage vs. $\\tau$")
    ax1.grid(True, ls=":", alpha=0.45)
    ax1.legend(loc="center right")
    ax1.set_ylim(bottom=-1)

    # Right: privacy-utility frontier at tau=5 -- (coverage, leakage) per config.
    pts = [("SHACL-only", cfg["shacl_only"]["cov"], cfg["shacl_only"]["leak"], RED, "s"),
           ("ours", cfg["ours"]["cov"], cfg["ours"]["leak"], GREEN, "o"),
           ("DP $\\epsilon$=1", 100.0, cfg["dp"]["eps_1.0"]["leak"], BLUE, "^"),
           ("DP $\\epsilon$=0.5", 100.0, cfg["dp"]["eps_0.5"]["leak"], "#7E57C2", "D")]
    for name, cov, leak, col, mk in pts:
        ax2.scatter([cov], [leak], color=col, marker=mk, s=70, zorder=3, edgecolor="white", linewidth=0.6)
        dy = 1.2 if name != "ours" else -2.6
        ax2.annotate(name, (cov, leak), textcoords="offset points", xytext=(-4, 8 if dy > 0 else -12),
                     fontsize=7.5, ha="right", color=col, fontweight="bold")
    ax2.set_xlabel("coverage (% releases admitted)")
    ax2.set_ylabel(f"small cells leaked (of {M})")
    ax2.set_title("Privacy--utility at $\\tau=5$")
    ax2.grid(True, ls=":", alpha=0.45)
    ax2.set_xlim(45, 108); ax2.set_ylim(-3, M + 4)
    ax2.text(70, M * 0.62, "exact counts;\n0 leak", ha="center", fontsize=7,
             color=GREEN, fontweight="bold")
    ax2.text(100, cfg["dp"]["eps_0.5"]["leak"] - 5, "noisy counts\n(still leaks)", ha="center",
             fontsize=7, color="0.35")
    fig.tight_layout()
    fig.savefig(OUT / "leakage.pdf")
    plt.close(fig)
    print("leakage.pdf written")


if __name__ == "__main__":
    coverage_figure()
    latency_figure()
    ablation_figure()
    modeleval_figure()
    leakage_figure()
