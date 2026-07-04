"""E3 -- Does "no evidence, no claim" separate real medical hallucinations?

Our contract's guarantee is *reference grounding*: a claim may pass only if every
cited reference resolves into released evidence. This experiment tests a tempting
but insufficient alternative -- lexical attestation against released text -- on
real medical-hallucination data without invoking an LLM or a probabilistic NLI model.

MedHallu (1000 QA): treat `Knowledge` as the released evidence. For each item we
score how much of an answer is attested in that evidence and check whether a
grounding gate (admit iff attestation >= tau) separates the Ground-Truth answer
(grounded) from the Hallucinated answer (introduces unsupported claims).

K-QA (201 QA): reports the entailment-coverage metric definition (Must-Have
statements) + dataset stats.

Honest caveat: the attestation score here is a transparent lexical proxy, not the
production gate. E3 is a boundary result: lexical support does not separate
plausible medical hallucinations from ground truth, so the paper scopes its claim
to structural reference admissibility (see E2).

Run:
    experiments/.venv/bin/python experiments/e3_hallucination/run_grounding_gate.py
"""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
MEDHALLU = ROOT / "data" / "raw" / "medhallu" / "pqa_labeled.parquet"
KQA = ROOT / "data" / "raw" / "kqa" / "questions_w_answers.jsonl"

_STOP = set(
    "the a an of and or to in is are was were be been being for on with as by at from "
    "that this these those it its their they them which who whom into within during "
    "can could may might will would should has have had do does did not no than then "
    "such also more most some any other between via due using used use results result "
    "study studies patients patient cells cell role play".split()
)
_TOK = re.compile(r"[a-z0-9]+")


def tokens(text: str) -> list[str]:
    return [t for t in _TOK.findall(str(text).lower()) if len(t) >= 3 and t not in _STOP]


def bigrams(toks: list[str]) -> set[tuple[str, str]]:
    return set(zip(toks, toks[1:]))


def attestation(answer: str, evidence: str) -> float:
    """Fraction of the answer's salient bigrams that appear in the evidence.
    Falls back to unigram attestation for very short answers."""
    a_tok, e_tok = tokens(answer), tokens(evidence)
    a_bi, e_bi = bigrams(a_tok), bigrams(e_tok)
    if len(a_bi) >= 5:
        return len(a_bi & e_bi) / len(a_bi)
    e_set = set(e_tok)
    return (sum(1 for t in a_tok if t in e_set) / len(a_tok)) if a_tok else 1.0


def auc(pos: list[float], neg: list[float]) -> float:
    """P(score(grounded) > score(hallucinated)) via rank statistic (ties=0.5)."""
    wins = ties = 0
    neg_sorted = sorted(neg)
    import bisect
    for p in pos:
        lo = bisect.bisect_left(neg_sorted, p)
        hi = bisect.bisect_right(neg_sorted, p)
        wins += lo
        ties += hi - lo
    return (wins + 0.5 * ties) / (len(pos) * len(neg))


def balanced_threshold(pos: list[float], neg: list[float]) -> tuple[float, float, float, float]:
    """Pick tau maximizing balanced accuracy (grounded pass / hallucinated block)."""
    best = (-1.0, 0.0, 0.0, 0.0)
    cands = sorted(set(pos + neg))
    for tau in cands:
        gt_pass = sum(1 for p in pos if p >= tau) / len(pos)
        hall_block = sum(1 for n in neg if n < tau) / len(neg)
        bal = (gt_pass + hall_block) / 2
        if bal > best[0]:
            best = (bal, tau, gt_pass, hall_block)
    return best


def run_medhallu() -> None:
    df = pd.read_parquet(MEDHALLU)
    gt = [attestation(r["Ground Truth"], r["Knowledge"]) for _, r in df.iterrows()]
    hl = [attestation(r["Hallucinated Answer"], r["Knowledge"]) for _, r in df.iterrows()]
    print("=== E3 / MedHallu (n=%d): grounding-attestation separation ===" % len(df))
    print(f"mean attestation  ground-truth : {sum(gt)/len(gt):.3f}")
    print(f"mean attestation  hallucinated : {sum(hl)/len(hl):.3f}")
    # bootstrap 95% CI for the AUC (1000 resamples of paired GT/hallucinated)
    import random as _r
    rg = _r.Random(0)
    n = len(gt)
    bs = []
    for _ in range(1000):
        idx = [rg.randrange(n) for _ in range(n)]
        bs.append(auc([gt[i] for i in idx], [hl[i] for i in idx]))
    bs.sort()
    lo, hi = bs[int(0.025 * len(bs))], bs[int(0.975 * len(bs))]
    print(f"AUC (grounded > hallucinated)  : {auc(gt, hl):.3f}  (95% CI {lo:.3f}-{hi:.3f}; CI upper < 0.5 -> below chance)")
    bal, tau, gt_pass, hall_block = balanced_threshold(gt, hl)
    print(f"best tau={tau:.3f}: grounded-pass={gt_pass:.1%}  hallucinated-blocked={hall_block:.1%}  (bal acc={bal:.1%})")

    print("\n  by difficulty (AUC):")
    for level in ("easy", "medium", "hard"):
        sub = df[df["Difficulty Level"] == level]
        if len(sub) == 0:
            continue
        g = [attestation(r["Ground Truth"], r["Knowledge"]) for _, r in sub.iterrows()]
        h = [attestation(r["Hallucinated Answer"], r["Knowledge"]) for _, r in sub.iterrows()]
        print(f"    {level:<7} n={len(sub):<4} AUC={auc(g, h):.3f}  hall_block@tau={sum(1 for x in h if x < tau)/len(h):.1%}")

    print("\n  hallucination categories (mean attestation; lower = easier to catch):")
    cats = df.groupby("Category of Hallucination")["Hallucinated Answer"]
    rows = []
    for cat, _ in cats:
        sub = df[df["Category of Hallucination"] == cat]
        h = [attestation(r["Hallucinated Answer"], r["Knowledge"]) for _, r in sub.iterrows()]
        rows.append((cat, len(sub), sum(h) / len(h), sum(1 for x in h if x < tau) / len(h)))
    for cat, n, mean_h, block in sorted(rows, key=lambda x: x[2]):
        print(f"    {cat[:46]:<46} n={n:<4} mean={mean_h:.3f} blocked@tau={block:.1%}")


def _as_list(v) -> list:
    if isinstance(v, list):
        return v
    if isinstance(v, str) and v.strip():
        for parser in (json.loads, ast.literal_eval):
            try:
                x = parser(v)
                if isinstance(x, list):
                    return x
            except Exception:
                pass
        return [s for s in re.split(r"',\s*'", v.strip().strip("[]'\"")) if s]
    return []


def run_kqa() -> None:
    import json  # noqa: F811 (used by _as_list at module scope too)
    recs = [json.loads(l) for l in open(KQA, encoding="utf-8")]
    must = [len(_as_list(r.get("Must_have"))) for r in recs]
    nice = [len(_as_list(r.get("Nice_to_have"))) for r in recs]
    print("\n=== E3 / K-QA (n=%d): entailment-coverage metric ===" % len(recs))
    print(f"total Must-Have gold statements : {sum(must)} (mean {sum(must)/len(recs):.1f}/question)")
    print(f"total Nice-to-Have statements   : {sum(nice)} (mean {sum(nice)/len(recs):.1f}/question)")
    # coverage of Must-Have statements attested in the reference doctor answer
    cov = []
    for r in recs:
        stmts = _as_list(r.get("Must_have"))
        if not stmts:
            continue
        ans = r.get("Free_form_answer", "")
        cov.append(sum(1 for s in stmts if attestation(s, ans) >= 0.5) / len(stmts))
    print(f"Must-Have entailment coverage (gold answer, tau=0.5): {sum(cov)/len(cov):.1%}")
    print("  (defines the grounding-completeness metric: admitted hypothesis must entail all Must-Have)")


def main() -> int:
    run_medhallu()
    run_kqa()
    print("\nGuarantee = reference grounding (claim attested by released evidence).")
    print("Caveat: lexical attestation proxy here; production gate = card-level ref resolution (E2).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
