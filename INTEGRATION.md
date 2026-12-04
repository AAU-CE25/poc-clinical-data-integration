# Clinical data, 3D and survival model: completed integration

The main dashboard now connects the existing patient lakehouse, verified local 3D surfaces and the preserved LUAD clinical survival model. The delivery includes the data, meshes, trained artifacts, real prediction exports and a populated prediction table.

## What was connected

| Part | Implemented work | Team ownership going forward |
|---|---|---|
| ML | `ML/build_predictions.py` exports the preserved Cox model's results with patient identity, feature values, source hashes, output version and explicit validation mode. | ML: feature definitions, training, validation, exports and model limitations. |
| Data infrastructure | `database/src/lakehouse_poc/lakehouse/predictions.py` validates JSON and appends immutable outputs to `gold/survival_predictions`. Original Gold patient bundles and pinned Silver records are preserved. | Infrastructure: patient identity, source data, storage, publication and versions. |
| Visualisation | `Visuals/vht_prediction_views.py` adds a patient-specific survival curve, 12/24-month cards and source details to the existing dashboard. Missing inputs and unsupported cohorts have explicit states. | Visualisation: patient selection, 3D assets, widgets and display of published results. |
| Reproducibility | Notebook 09 republishes the export idempotently. `ML/verify_integration.py` checks the real joins, original model outputs and patient switching. | Shared: maintain the interface and run checks before handing off changes. |

The dashboard reads published probabilities. It does not need a running prediction server or load an executable model file. This is an implemented batch integration; newly imported clinical records do not automatically trigger inference.

## Open it

Keep `Visuals`, `database` and `ML` together. In an existing notebook environment, install the viewer/database requirements from **Visuals** if needed:

```powershell
Set-Location .\Visuals
py -m pip install -r .\requirements.txt
py -m jupyterlab
```

Run **`python -m streamlit run vht_app.py`** from Visuals and select **`TCGA-50-5045`**. Select a publication explicitly if several are offered. In the Predictions view, the published survival panel shows the held-out prediction and its source details. An output-version selector is explicit when multiple prediction versions exist.

The bundled prediction table is already populated. Open **`09_connect_survival_model.ipynb`** to validate/re-publish the supplied JSON and inspect coverage. Re-running it does not duplicate rows, download data or retrain the model. Use **Refresh publications** in an already open dashboard after publication, or restart Streamlit after code changes.

## Actual coverage in this delivery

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

## Rebuild or extend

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

For automatic predictions from newly imported XML, the next substantive step is an XML-to-model-feature adapter: reconcile the exact stage, age, smoking and pack-year definitions against the TSV features, establish the permissible clinical cutoff, handle disagreements/missing inputs, then publish a new version with the actual input publication identity. That work should not silently replace the verified TSV-derived outputs.

LUSC training requires its own cohort/outcome audit and validation. Imaging predictors need reliable measurements, clinical time alignment and enough linked patients; the current 16-patient overlap is insufficient evidence for a robust imaging-survival model. Updating a timeline or rotating a surface does not update survival predictions.

## Verification and limits

The automated suites comprise **185 database/viewer checks and 17 preserved ML checks**, all passing. Seven additional subtests also pass. Checks cover immutable/idempotent storage, identity mismatches, corrupt outputs, probability constraints, explicit versions, unsupported cohorts, missing inputs and widget cleanup.

`ML/verification/integration_checks.json` records real-data coverage and actual dashboard selection across all four availability modes. All 509 OOF positive-day curves and horizons match the archived outputs; all 13 refit patients are absent from training. An imaging patient was checked with the real asset loader, and matching filter changes preserve the existing dashboard.

Both notebooks 06 and 09 were executed with IPython in process. An isolated Jupyter kernel could not start because this execution environment restricts kernel sockets. This verifies cell execution and Python widget behaviour, **not manual browser rendering or a Windows/Python 3.14 run**. These historical notebook tests are retained in Visuals/legacy; the final Streamlit evaluation is documented in Visuals/VISUALIZATION.md.

The delivery retains the original data and surfaces. `ML/verification/source_preservation.json` records comparison against the supplied archive. Internal validation, unknown predictor availability dates, sparse linked imaging and lack of external clinical validation remain material limitations. The output is a research demonstration, not a clinical decision system.
