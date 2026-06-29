"""Generate the paper's data figures into poster/template/figures/.

- coverage.png : grounding coverage vs dataset size (option D), recomputed from
  the production safe_count_table (all-or-nothing per table).
- latency.png  : closed-world admissibility vs OWL-DL reasoner, log scale
  (closed-world recomputed here; OWL-DL = measured HermiT numbers from
  run_dl_baseline.py).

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
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src"
OUT = ROOT / "poster" / "template" / "figures"
OUT.mkdir(parents=True, exist_ok=True)
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from pi_agent.addons.data_common import safe_count_table  # noqa: E402


def coverage_figure() -> None:
    # Same computation as cd_audit/run_audit.py (matching N-list, T, seed, call
    # order) so the figure reproduces Table 4 exactly.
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
            counts = {f"class_{k}": int(draw[k]) for k in range(K) if draw[k] > 0}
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
    fig.savefig(OUT / "coverage.png", dpi=200)
    plt.close(fig)
    print("wrote", OUT / "coverage.png", "->", [round(c, 1) for c in cov])


def latency_figure() -> None:
    Ns = [10, 100, 1000, 5000]
    # closed-world admissibility: recompute here (microseconds)
    cw_us = []
    for n in Ns:
        released = {f"card_{i}" for i in range(n)}
        cited = [f"card_{i}" for i in range(min(3, n))]
        t0 = time.perf_counter()
        for _ in range(20000):
            all(r in released for r in cited)
        cw_us.append((time.perf_counter() - t0) / 20000 * 1e6)
    # OWL-DL HermiT total per call (ms->us), representative best-of-3 run from
    # run_dl_baseline.py; absolute values are machine-dependent. JVM startup floor
    # (~214 ms) shown as a dashed line.
    dl_us = [218e3, 246e3, 340e3, 722e3]
    floor_us = 214e3

    fig, ax = plt.subplots(figsize=(3.4, 2.5))
    ax.plot(Ns, dl_us, "s-", color="#d62728", lw=2, ms=5, label="OWL-DL reasoner call (HermiT)")
    ax.axhline(floor_us, color="#d62728", ls="--", lw=1, alpha=0.6, label="JVM startup floor")
    ax.plot(Ns, cw_us, "o-", color="#2ca02c", lw=2, ms=5, label="closed-world (ours)")
    ax.set_xscale("log")
    ax.set_yscale("log")
    ax.set_xlabel("released evidence nodes (log)")
    ax.set_ylabel("per-check latency ($\\mu$s, log)")
    ax.grid(True, which="both", ls=":", alpha=0.5)
    ax.legend(fontsize=6.5, loc="center right")
    ax.set_title("Admissibility: set membership vs a DL call", fontsize=9)
    fig.tight_layout()
    fig.savefig(OUT / "latency.png", dpi=200)
    plt.close(fig)
    print("wrote", OUT / "latency.png", "cw_us=", [round(x, 3) for x in cw_us])


if __name__ == "__main__":
    coverage_figure()
    latency_figure()
