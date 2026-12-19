# Clinical publications, imaging and archived survival estimates

The dashboard links the existing patient lakehouse, locally prepared study surfaces and archived estimates from the LUAD clinical Cox model. The repository includes trained artifacts and the prediction export. The publication store, populated Gold prediction table, source scans and prepared meshes are built or restored separately. [Data and asset requirements](docs/vht/data-and-feasibility.md) · [Standalone dashboard guide](Visuals/STANDALONE.md)

## What was connected

| Part | Implemented work |
|---|---|
| ML | [Export builder](ML/build_predictions.py) packages estimates with patient identity, feature values, source hashes, output version and explicit validation mode. |
| Data infrastructure | [Prediction publisher](database/src/lakehouse_poc/lakehouse/predictions.py) validates JSON and appends immutable outputs to `gold/survival_predictions` separately from patient bundles and pinned Silver records. |
| Visualisation | [Prediction view](Visuals/vht_prediction_views.py) displays patient-specific survival curves, 12/24-month cards and provenance. Missing inputs and unsupported cohorts have explicit states. |
| Reproducibility | [Notebook 09](Visuals/09_connect_survival_model.ipynb) republishes the export idempotently. [Integration verification](ML/verify_integration.py) checks real joins, archived outputs and patient switching. |

The dashboard reads published probabilities. It does not need a running prediction server or load an executable model file. This is an implemented batch integration; newly imported clinical records do not automatically trigger inference.

## Open it

Install the viewer requirements as described in the [quickstart](README.md#run-the-bundled-replay). If the local TCGA publication store is absent, use [notebook 08](Visuals/08_import_full_cohorts.ipynb) first. Then run [notebook 09](Visuals/09_connect_survival_model.ipynb) from `Visuals` to validate and publish the [tracked export](ML/exports/survival_predictions.json). Open JupyterLab with the project environment:

```powershell
Push-Location Visuals
& ..\.venv\Scripts\python.exe -m jupyterlab
Pop-Location
```

Launch Streamlit from the repository root using the quickstart. Open **Patient workspace → TCGA publications**, select **GDC publications** and patient `TCGA-50-5045`, and choose the publication. In **Models and outputs → Model library**, select the Cox survival entry to see the archived held-out estimate and its source details. Select an output version if several are offered. Re-running notebook 09 republishes the supplied export idempotently using the existing clinical publication store. Use **Refresh publications** if the dashboard was already open.

## Recorded integration coverage

| Cohort and output mode | Patients | Interpretation |
|---|---:|---|
| LUAD · `out_of_fold` | 509 | Stored curves produced during nested internal validation; each patient was excluded from the fitting and tuning data for its outer fold. |
| LUAD · `refit_unseen_patient` | 13 | Additional inference using the final fitted model; these patients have clinical features but unusable survival-outcome times and were excluded from its training. They are not additional validation cases. |
| LUAD · `unavailable` | 63 | No primary clinical diagnosis in the model's source archive; no probabilities are generated. |
| LUSC · unsupported | 504 | The LUAD model is not validated for this cohort; no LUAD predictions are displayed. |
| **Total published patients** | **1,089** | **522 have a survival output; 509 contributed to internal evaluation.** |

There are 1,090 clinical publication snapshots. The 22 patients with published imaging include **16 with a survival output**. Clinical prediction does not require imaging. Surfaces are scan context and are not predictors in this model.

The integration does not improve the model's measured performance. The preserved internal results remain approximately **C-index 0.647**, **12-month IPCW Brier 0.102** and **24-month IPCW Brier 0.177** for the clinical Cox model. These describe internal research evaluation, not clinical readiness. Detailed methods/results remain in `ML/survival_demo/`.

## Data contract and provenance

The canonical contract is validated by `validate_prediction` in `predictions.py`; the packaged export is a complete real example. The JSON envelope has `schema_version: 1` and a `predictions` array.

| Field | Meaning |
|---|---|
| `patient_id`, `cohort_id` | Join key to a published patient; publishing rejects unknown patient/cohort pairs. |
| `prediction_id` | SHA-256 identity of the complete canonical prediction record, excluding the ID itself. |
| `model` | Cox model family, version, LUAD training cohort and the packaged final-refit artifact hash. |
| `generation_source` | For OOF records, the stored-curve artifact hash and fold-map hash; for extra inference, the final-refit hash. The final-refit artifact is not falsely identified as the producer of OOF curves. |
| `input_snapshot` | Original clinical TSV archive hash, feature-pipeline hash and patient feature-snapshot identity. |
| `features`, `missing_inputs` | Age, sex, broad pathological stage, smoking status and pack-years actually supplied to the model; missingness remains visible. |
| `mode`, `outer_fold`, `evaluation_eligible` | Distinguish held-out validation, additional inference and unavailable output. |
| `endpoint`, `time_origin`, `time_unit` | Overall survival, recorded diagnosis, days. |
| `horizons`, `survival_curve` | Probabilities at 365/730 days and a sampled monotone curve; probabilities are in [0,1]. |
| `input_bundle_id` | **Null:** the selected XML publication was not the inference input. |
| `view_binding` | `patient_identity_only`: display association by patient, not an assertion that the selected XML version generated the prediction. |
| `prediction_context` | `retrospective_initial_clinical_annotation`. |
| `prediction_day`, `input_cutoff_day` | **Null:** the source does not establish clinical availability dates for all predictors. |

The source clinical archive is `clinical.project-tcga-luad.2026-10-02.tar.gz`. Its hash and the feature pipeline hash are checked against the original run manifest before export. The exporter compares rebuilt feature rows to the archived evaluation cohort and verifies training membership before additional inference. Outcome fields are not included as predictors.

The 509 held-out curves retain every positive-day probability, including the validated 365/730-day values. The display anchors day zero at 1 because all training follow-up times are positive; the underlying step-function implementation otherwise extends its first observed value leftward. The remaining curve is a 15-day sample with the two horizons added, not a complete event-time curve. No individual confidence intervals are invented.

The publisher keeps the exact export bytes in content-addressed Bronze storage and appends prediction records to a separate Gold table. It rejects changed output under an existing patient/model-version key. Publishing identical output is idempotent. The clinical bundle format remains unchanged, including its `predictions: null` field; unsupported embedded prediction payloads remain rejected.

## Optional survival export rebuild

The normal dashboard uses the single `Visuals/requirements.txt`; no additional survival-training package is needed to display or publish the cached outputs. The following optional rebuilding workflow uses the original exact ML dependencies and was verified with **Python 3.12.14**. It does not require changing a teammate's working Python 3.14 viewer environment.

From the project root, create a dedicated environment if needed, then run:

```powershell
py -3.12 -m venv .venv-ml
& .\.venv-ml\Scripts\python.exe -m pip install -r .\ML\survival_demo\requirements.txt
Set-Location .\Visuals
& ..\.venv-ml\Scripts\python.exe -m pip install -r .\requirements.txt
Set-Location ..
& .\.venv-ml\Scripts\python.exe .\ML\build_predictions.py
& .\.venv-ml\Scripts\python.exe -m lakehouse_poc.lakehouse.predictions .\ML\exports\survival_predictions.json --lakehouse-root .\database\data\lakehouse_pilot
& .\.venv-ml\Scripts\python.exe .\ML\verify_integration.py
```

Only load the packaged/trusted model artifacts. `build_predictions.py` exports existing artifacts; the original training and refinement notebooks remain under `ML/survival_demo/` for a deliberate new experiment. Preserve old outputs when introducing a new model version.

Inference from future XML inputs would require verified reconciliation of stage, age, smoking and pack-year definitions, an established clinical cutoff, explicit treatment of disagreement and missing inputs, and a version tied to its actual input publication.

LUSC training requires its own cohort/outcome audit and validation. Imaging predictors need reliable measurements, clinical time alignment and enough linked patients; the current 16-patient overlap is insufficient evidence for a robust imaging-survival model. Updating a timeline or rotating a surface does not update survival predictions.

## Verification and limits

The historical integration verification recorded **185 database/viewer checks and 17 preserved ML checks**, plus seven subtests, passing. Checks cover immutable/idempotent storage, identity mismatches, corrupt outputs, probability constraints, explicit versions, unsupported cohorts, missing inputs and widget cleanup.

[Integration checks](ML/verification/integration_checks.json) record real-data coverage and dashboard selection across all four availability modes. All 509 held-out positive-day curves and horizons matched the archived outputs. All 13 refit patients were absent from training. The checks also used the real asset loader for one imaging patient and exercised filter changes.

[Legacy notebook 06](Visuals/legacy/06_lakehouse_dashboard.ipynb) and [notebook 09](Visuals/09_connect_survival_model.ipynb) were executed with IPython in process. Kernel socket restrictions prevented a separate Jupyter kernel from starting. The resulting evidence covers cell execution and Python widget behavior. [Streamlit software and imaging checks](Visuals/VISUALIZATION.md) are recorded separately.

[Source preservation checks](ML/verification/source_preservation.json) record comparison against the original integration archive. Internal validation, unknown predictor availability dates, sparse linked imaging and lack of external clinical validation remain material limitations. The estimates are for research use.
