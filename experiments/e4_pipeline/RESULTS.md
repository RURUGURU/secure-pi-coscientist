# E4 results — End-to-end: train on RetinaMNIST → evidence cards → contract

Reproduce:
```bash
experiments/.venv/bin/python experiments/e4_pipeline/run_training_pipeline.py
```

Run on 2026-06-29 (scikit-learn 1.6.1; LogisticRegression on raw pixels):

```
RetinaMNIST: train=1080 val=120 test=400  (5 DR grades)
split-leakage: 0 duplicate images across train/val/test

=== model: referable-DR (grade>=2) ===
AUC=0.80 (95% CI 0.75-0.84)  accuracy=0.71  prevalence=0.45  majority-baseline=0.55

=== Release-Grounding Contract gate (real model output) ===
  [PASS] class_balance/train   {grade_0:486, 1:128, 2:206, 3:194, 4:66}
  [PASS] class_balance/val     {grade_0:54, 1:12, 2:28, 3:20, 4:6}
  [PASS] class_balance/test    {grade_0:174, 1:46, 2:92, 3:68, 4:20}
  [PASS] split_leakage
  [PASS] model_metrics         (auc=0.800, accuracy=0.713)
  [PASS] subgroup_metrics      (per-grade referable accuracy)
  [PASS] error_analysis        {grade_0:32, 1:24, 2:31, 3:22, 4:6}
7/7 real evidence cards are release-admissible (= citable).

=== small-cohort demo (small clinical site, n=40 sampled from test) ===
  cohort per-grade counts: {grade_0:15, 1:5, 2:10, 3:7, 4:3}
  safe_count_table -> suppressed=True (all-or-nothing)
  [BLOCK] cohort_raw (unsuppressed): public_release_blocked:small_count:$.tables[0].rows[4].n
  [PASS]  cohort_safe (suppressed)
```

## Takeaways for the poster
- **Real learning leg.** The worker trains a referable-DR classifier (grade≥2) on
  RetinaMNIST: **test AUC 0.800**, accuracy 0.713 (logistic regression on raw
  pixels — modest by design; the point is a *real* measured model, not SOTA).
- **End-to-end contract.** All **7/7** aggregate evidence cards the model produces
  (3× class balance, split-leakage=0, model metrics, subgroup accuracy,
  error analysis) are **release-admissible = citable** — the live pipeline a poster
  reviewer can run.
- **The contract bites on small cohorts (real data).** A 40-patient site sample
  has a real small cell (grade_4 n=3); the raw table is **BLOCKED**
  (`small_count`), and the production `safe_count_table` suppression makes the
  card pass — privacy and citability are the same gate, on real model output.

## Honesty / scope
- AUC 0.800 is a logistic-regression baseline on raw 28×28 pixels; it is a real
  but deliberately simple model (the contribution is the contract, not the model).
- On full RetinaMNIST splits every aggregate cell exceeds the threshold, so the
  contract is a no-op there (7/7 pass); suppression is exercised on the small
  cohort (here) and on controlled small cells (E1 headline, C/D curve).
