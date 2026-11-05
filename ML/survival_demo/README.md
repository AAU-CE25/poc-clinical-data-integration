# TCGA-LUAD survival prediction demo

Executed ML experiments for the 3DTwin project. They estimate overall
survival at 365 and 730 days from recorded diagnosis using initial clinical
annotations. The archive includes the input data, source code, trained models,
patient-level predictions, validation results, figures and two notebooks.

## Follow-up: calibration and additional predictors

Open `04_calibration_and_features.ipynb` for the new experiment, or read
`FOLLOWUP.md` for its interpretation. The original notebook and results remain
available for comparison. The follow-up uses exactly the same 509 patients and
five outer folds, and verifies that the original clinical Cox predictions are
reproduced before comparing changes.

Adding prior malignancy gives a small improvement: C-index 0.6470 → 0.6485 and
24-month Brier 0.17736 → 0.17516. The conditional paired bootstrap interval for
the Brier difference includes zero; a dependable improvement is not established.
TNM and detailed stage do not improve overall performance. Cross-fitted
recalibration changes the probability error very little. The original clinical
Cox remains the default; the saved follow-up models are exploratory candidates.

To rerun the follow-up: `python vht_refinement.py`. It writes only
`results_followup/` and `models_followup/`, preserving the first experiment.
The new notebook also has a `RERUN_FOLLOWUP` switch and editable prediction inputs.
Both notebooks need the complete extracted package.

## Results from the first experiment

| Model | Uno C at 24 months, mean ± fold SD | Brier at 12 months | Brier at 24 months |
|---|---:|---:|---:|
| Training-fold Kaplan–Meier | 0.500 ± 0.000 | 0.105 | 0.186 |
| Cox: age and sex | 0.479 ± 0.080 | 0.106 | 0.186 |
| Cox: clinical variables | 0.647 ± 0.043 | 0.102 | 0.177 |
| Random Survival Forest: clinical variables | 0.623 ± 0.079 | 0.101 | 0.182 |

The clinical Cox improves risk ranking over age/sex in this internal experiment.
The improvement in probability error is modest; group calibration still shows
deviations. Neither clinical reliability nor statistically significant model-family
superiority is established. Use the unrounded CSVs for analysis.

## Start here

1. Extract the entire ZIP, keeping its folder structure.
2. Create a Python 3.12 environment and install `requirements.txt`.
3. Open `03_survival_prediction_demo.ipynb` in VS Code or Jupyter using that
   environment. The notebook opens the supplied results and trained models.
4. Edit the illustrative patient in the prediction cell to try different inputs.
5. Set `RERUN_TRAINING = True` in the notebook to rerun the full nested benchmark.

Windows PowerShell:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
```

macOS/Linux:

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

The notebook requires this folder's `vht_survival.py`, data and model files.
If using a Jupyter interface instead of VS Code, install JupyterLab in the same
environment (`python -m pip install jupyterlab`).

## Run without a notebook

Use your environment's Python executable in place of `python` below.

```bash
python vht_survival.py train
python vht_survival.py predict --input example_patient.json --output predictions.csv
python vht_survival.py predict --model models/RSF_clinical.joblib --input example_patient.json --output forest_predictions.csv
python -m unittest discover -s tests -v
```

Verification for the first experiment: all 9 unit checks passed; all 11 notebook code cells
completed, including both saved-model prediction examples. The notebook was
executed with IPython in-process because the build environment disallows kernel
sockets. The helper `execute_notebook_inprocess.py` reproduces that mode; the
notebook keeps ordinary Python 3 kernel metadata for normal local Jupyter use.
No interactive Jupyter UI test was performed.

`train` replaces this experiment's generated results and models. It never changes
the source archive. Retraining takes a few minutes on a CPU; a GPU is unnecessary.
Joblib files should only be loaded from trusted sources, with matching package
versions. The included requirement pins match the environment used here.

## Cohort and endpoint

Source: `clinical.project-tcga-luad.2026-10-02.tar.gz`, supplied by the user.
The source SHA-256 is recorded in `results/run_manifest.json` and `protocol.json`.

The 585 case identifiers include 63 without a primary clinical diagnosis. After
excluding 13 further patients with unusable outcome times, 509 patients remain:
183 deaths and 326 right-censored observations. Missing outcomes are never imputed.
The previous age/sex notebook had 499 patients; this version retains 10 patients
with missing age and learns the imputation only from each training fold.

- Death: use the documented time to death.
- Alive: censor at the largest nonnegative recorded follow-up time across the
  follow-up table and primary-diagnosis last-contact field.
- Exclude missing/nonpositive outcome times, unknown vital status, non-diagnosis
  time origins, and contradictory follow-up-after-death records.
- Entity joins are validated and export duplicates never become independent patients.

Predictors are age, recorded sex, broad pathological stage I–IV, tobacco status
and pack-years. The reference Cox uses age and sex only. Historical stage
subcategories are mapped explicitly to broad groups; AJCC edition is retained
in the audit but no current-edition equivalence is claimed. Missing pack-years
are not automatically coded as zero, even for never-smokers.

## Prediction time and interpretation

**This is a diagnosis-anchored retrospective clinical-annotation benchmark.**
Pathological stage and smoking availability are not timestamped in this export.
Their use assumes the initial clinical annotation is available; a live prediction
at the instant of diagnosis is not established. A prospective or postoperative
application needs a verified prediction anchor and availability dates. The model
is a research component toward a VHT, not a validated clinical prediction tool.

No future tumour state, treatment outcome, final follow-up duration or vital status
is used as a feature. This version predicts all-cause survival. It does not infer
tumour size, progression, treatment benefit or individual causal effects. Changing
an input illustrates how the fitted association changes a prediction, not how an
intervention would change that person's outcome.

## Validation protocol

- Five outer folds, stratified by observed death indicator; one row per patient.
- Three inner folds for hyperparameter selection in each outer training set.
- Cox L2 penalties: 0.1, 1, 10. Forest: 200 trees, minimum leaf 10 or 20, maximum
  features `sqrt` or 1.0. No post-result expansion of this grid.
- Selection: mean IPCW Brier score at days 365 and 730 (lower is better).
- Imputation, scaling and encoding are fitted within each training fold.
- Comparators: training-only Kaplan–Meier; age/sex Cox; clinical Cox; clinical forest.
- Report Uno's C through 730 days using 24-month risk, time-dependent AUC at both
  horizons, Brier scores and integrated Brier score over days 30–730.
- IPCW censoring estimates come only from training patients. Validation outcome
  times beyond day 731 are administratively censored at 731 for metric support;
  this preserves events and controls at both requested horizons. Models use full
  observed training follow-up.
- Calibration uses five groups of pooled out-of-fold probabilities and group
  Kaplan–Meier survival with 95% intervals. This is a coarse exploratory diagnostic,
  not individual uncertainty or a recalibration fitted on the evaluation set.
- Mean ± SD across five outer folds is not a confidence interval. The cohort was
  explored in earlier notebooks; these are internal resampling estimates, not an
  untouched independent test or external validation.

The clinical Cox is the prespecified default demo model for interpretability.
The forest remains available for comparison; model-family selection from these
same results would need further evaluation. Final saved models use all 509
patients after a separate three-fold tuning run. **Their training predictions
must not be presented as validation.** Use `out_of_fold_predictions.csv` to
inspect existing TCGA patients without having trained on that patient.

## Input schema

| Field | Allowed input |
|---|---|
| `age` | Adult age in years, or null; age-obfuscated values in the source require caution |
| `sex` | `female`, `male`, or null, matching the source encoding |
| `stage` | `I`, `II`, `III`, `IV`, or null |
| `smoking_status` | `never`, `current`, `former_recent` (quit ≤15 years), `former_15plus`, `former_unknown`, or null |
| `pack_years` | Nonnegative cumulative tobacco exposure, or null |
| `patient_id` | Optional display ID; never a predictor |

Outputs are probabilities between 0 and 1. Multiply by 100 only for display.
No individual prediction interval is estimated. Missing-input names are returned
so the caller can distinguish complete and imputed profiles. Very sparse groups
and profiles far from this historical cohort require particular caution.

## Contents

- `03_survival_prediction_demo.ipynb`: walkthrough and editable prediction example.
- `vht_survival.py`: preparation, training, validation, plotting and inference.
- `models/`: refitted Cox and forest with preprocessing and provenance.
- `results/model_comparison.csv`: outer-fold mean and SD, accompanied by fold metrics.
- `results/out_of_fold_predictions.csv`: one held-out prediction per patient/model.
- `results/out_of_fold_curves.npz`: held-out curves for all patients.
- `results/patient_screening.csv`: eligibility, provenance and exclusion reasons.
- `results/data_audit.json`: counts, missingness and horizon support.
- `results/protocol.json`: fixed design and limitations.
- `results/inner_tuning.json`: complete inner tuning results per outer fold.
- `results/cox_coefficients.csv`: full-data penalized associations, without inferential p-values.
- `tests/`: meaningful checks for censoring, patient identity, preprocessing and inference.

## Next experiments

The follow-up now inspects calibration, fold variation, additional predictors,
and a leakage-safe recalibration experiment. For the next endpoint, adjudicate
progression dates against TCGA-CDR before building a PFI model; missing event flags
must not become negatives. Later add fixed-time landmark predictions using only
observations available at each landmark. External validation needs another suitable
cohort; adding TCGA-CDR labels to the same patients is not external validation.

## Method references

- [Liu et al., TCGA clinical outcome resource, Cell 2018](https://pmc.ncbi.nlm.nih.gov/articles/PMC6066282/)
- [Official TCGA-CDR supplement](https://gdc.cancer.gov/about-data/publications/PanCan-Clinical-2018)
- [scikit-survival evaluation methods](https://scikit-survival.readthedocs.io/en/stable/user_guide/evaluating-survival-models.html)
- [Cox model](https://scikit-survival.readthedocs.io/en/stable/api/generated/sksurv.linear_model.CoxPHSurvivalAnalysis.html)
- [Random Survival Forest](https://scikit-survival.readthedocs.io/en/stable/api/generated/sksurv.ensemble.RandomSurvivalForest.html)
