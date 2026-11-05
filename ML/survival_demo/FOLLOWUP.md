# Calibration and additional features: follow-up experiment

The additional experiments give a more informative assessment, but no large
performance improvement. Prior malignancy is the most promising small extension.
The current results do not establish that it will outperform the original model
in an independent cohort. The original clinical Cox remains the default demo.

This report describes the recorded run on 29 October 2026. All results are from
held-out patients within internal cross-validation. The original cohort had
already been explored; these are development comparisons, not a fresh test set.

## What was tested

Each candidate retains age, sex, smoking status and pack-years.

| Candidate | Change from original clinical Cox | Usable annotations among 509 patients |
|---|---|---:|
| Detailed stage | Replace broad stage I–IV with recorded substages | 501 |
| TNM | Replace broad stage with broad pathological T, N and M categories | T: 506; N: 498; M: 365 |
| Prior malignancy | Keep original features and add history of another malignancy | 509 |
| Recalibrated Cox | Keep original features; estimate one positive hazard multiplier using training-only cross-fitted predictions | All 509 contribute across outer folds |

TX, NX and MX remain missing: MX is not M0. T1a/T1b and T2a/T2b map to their broad
T categories, and M1a/M1b map to M1. These are historical annotations from mixed
AJCC editions, not a conversion to a current staging system. Stage I or II without
a letter is kept as recorded rather than assigned an invented substage.

The feature audit is in `results_followup/feature_audit.csv`. Histology and
anatomical location have usable observations but were deferred to keep this
experiment bounded; no claim is made that every available variable has been
exhausted. Residual disease is postoperative and has no verified prediction
landmark. Future tumour states and treatment outcomes remain excluded.

## Results

| Model | Uno C at 24 months ↑ | Brier at 12 months ↓ | Brier at 24 months ↓ |
|---|---:|---:|---:|
| Original clinical Cox | 0.6470 | 0.10173 | 0.17736 |
| Detailed stage | 0.6341 | 0.10367 | 0.17974 |
| TNM | 0.6213 | 0.10404 | 0.17753 |
| Add prior malignancy | 0.6485 | 0.10118 | 0.17516 |
| Recalibrated original Cox | 0.6470 | 0.10166 | 0.17691 |

These are equal-weight means of the original five validation folds. Exact
values and fold SDs are in `model_comparison.csv`; each fold is in
`fold_metrics.csv`. Fold SDs are not confidence intervals.

Prior malignancy reduces the 24-month Brier error by about 1.24% relative to the
original clinical Cox, with a lower error in all five folds. The absolute paired
difference is −0.002197. Its approximate 95% conditional bootstrap interval is
−0.004456 to +0.000093, which includes no improvement. The C-index improvement
is only 0.00146. This is a candidate worth preserving, not a confirmed upgrade.

Detailed stage has worse 24-month Brier in all five folds. TNM has mixed fold
results and essentially unchanged mean Brier, with lower discrimination.
Recalibration improves mean Brier very slightly, driven by one fold; four folds
have a slightly higher error. None of the four candidates has a conditional
24-month Brier difference interval wholly below zero.

![Candidate comparison](results_followup/comparison.png)

## What the calibration check means

The original Cox is close to the observed survival **on average**:

| Horizon | Mean held-out predicted survival | Observed Kaplan–Meier survival | Observed group 95% interval |
|---|---:|---:|---:|
| 12 months | 87.96% | 88.07% | 84.81%–90.67% |
| 24 months | 75.21% | 75.43% | 70.94%–79.32% |

This agreement does not establish individual probability accuracy. The five
probability groups show deviations: for example, one original-Cox group averages
69.6% predicted 24-month survival while its Kaplan–Meier estimate is 59.2%
(95% interval 48.0%–68.7%). Another averages 78.3% predicted versus 86.0% observed.
These exploratory groups are noisy, and their intervals are for observed group
survival, not uncertainty on an individual's predicted probability.

IPCW logistic diagnostics of the original Cox give a calibration slope of 0.991
at 12 months and 0.812 at 24 months (ideal: 1). The latter point estimate suggests
the prediction spread may be too wide; no slope confidence interval or
confirmatory claim is made. Slopes and intercepts are descriptive, and no
evaluation-set diagnostic coefficients are used for new-patient predictions.
The Brier score assesses overall probability error, not calibration alone.

The simple recalibration slightly worsens agreement of the overall mean at
24 months: 76.26% predicted versus 75.43% observed. Its tiny Brier improvement
therefore cannot be interpreted as a general correction of calibration. The
original average was already close; a global adjustment cannot repair every
subgroup mismatch. Recalibration is an experiment here, not an automatic fix.

![Detailed calibration](results_followup/calibration_detail.png)

## How leakage was prevented

1. The 509 patients, outcomes and five outer validation folds are unchanged.
2. Three inner folds select the Cox L2 penalty from 0.1, 1 and 10 using mean
   IPCW Brier at 365 and 730 days. Imputation, scaling and encoding are local
   to each training partition.
3. The calibration experiment generates predictions in a separate three-fold
   cross-fit inside each outer training set. Even alpha selection occurs inside
   each cross-fit training partition, excluding its calibration patients.
4. Censoring weights for calibration come from the corresponding cross-fit
   training partition. Censoring weights for evaluation come from the outer
   training partition. A patient censored before a horizon has zero contribution
   to the horizon's binary loss, not a fabricated survival or death label.
5. The multiplier c is fitted by weighted binary log loss at both horizons,
   constrained to 0.25–4. The transformation S_cal(t) = S(t)^c preserves valid
   survival probabilities, monotonicity over time and within-model risk ordering.
   It therefore cannot improve within-fold C-index. No multiplier hit a bound.
6. Outer validation patients enter only final evaluation. The cross-fit IDs and
   calibration factors are saved in `calibration_fits.json`.

The protocol was fixed before fitting these candidates. This still follows an
earlier examination of the cohort, so internal resampling does not make the
experiment an independent or confirmatory validation.

## Uncertainty and limitations

The paired bootstrap uses 2,000 patient resamples within the original outer
folds, with identical draws for each model comparison. It conditions on the
fitted models, censoring weights and split assignments. It does **not** capture
retraining variability, uncertainty in the censoring model, or repeated model
selection. Intervals are exploratory and are not corrected for multiple testing.
No statistical superiority or clinical usefulness is established from them.

![Conditional paired comparison](results_followup/paired_comparison.png)

There are 183 observed deaths across all follow-up but only 57 by 12 months and
105 by 24 months. Early censoring limits direct horizon outcome information.
The marginal IPCW method assumes the censoring distribution is adequate; it does
not remove bias if censoring depends on unmodelled prognosis. Initial pathological
stage and exposure availability still lack timestamps, so this remains a
retrospective diagnosis-anchored annotation benchmark, not a validated live
prediction at diagnosis or after surgery.

## Use and reproduce

Extract the complete ZIP and install the existing pinned `requirements.txt`.
Open `04_calibration_and_features.ipynb` with that Python environment. It includes
the audit, measured results, plots and an editable fictional patient example.

```bash
python vht_refinement.py
python -m unittest discover -s tests -v
```

The follow-up writes separate `results_followup/` and `models_followup/` folders.
The saved candidates are refitted on all 509 patients for research inference;
their predictions on those same patients are not validation. Use
`results_followup/out_of_fold_predictions.csv` when assessing existing patients.

```python
from vht_refinement import predict

new_patient = {
    "patient_id": "fictional_example",
    "age": 65,
    "sex": "female",
    "stage": "II",
    "smoking_status": "former_recent",
    "pack_years": 40,
    "prior_malignancy": "no",  # "yes", "no", or None if genuinely unknown
}
prediction = predict("models_followup/Cox_history.joblib", [new_patient])
```

For detailed stage, replace `stage` with `stage_detail` (IA, IB, I, IIA, IIB, II,
IIIA, IIIB, IV or None). For TNM, replace `stage` with `path_t` (T1–T4), `path_n`
(N0–N3), and `path_m` (M0 or M1); each accepts None. No individual confidence
intervals or causal treatment effects are returned. The notebook labels each
candidate explicitly rather than silently switching the original model.

## Recommended development decision

Retain the original Cox as the reference and carry forward the prior-malignancy
candidate for independent evaluation. Prioritize clinically compatible external
data, a verified prediction time and feature availability, and stronger outcome
curation. Searching more algorithms on these same folds could produce a better
development score without better generalization. A separate progression endpoint
still requires adjudicated event dates; this follow-up has not created one.

## Method references

- [scikit-survival: survival evaluation](https://scikit-survival.readthedocs.io/en/stable/user_guide/evaluating-survival-models.html)
- [scikit-survival: IPCW Brier score](https://scikit-survival.readthedocs.io/en/stable/api/generated/sksurv.metrics.brier_score.html)
- [scikit-survival: censoring estimator](https://scikit-survival.readthedocs.io/en/stable/api/generated/sksurv.nonparametric.CensoringDistributionEstimator.html)
- [Austin, Harrell and van Klaveren: calibration curves for survival models, 2020](https://pubmed.ncbi.nlm.nih.gov/32548928/)
- [GDC clinical data standardization](https://gdc.cancer.gov/about-data/gdc-data-processing/clinical-data-standardization)

The implementation uses coarse grouped KM and weighted logistic diagnostics;
it does not claim to reproduce the smoothed ICI method in Austin et al.
