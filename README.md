# Lung cancer patient visualisation — VHT research prototype

This semester project explores how clinical data, patient-specific imaging and predictive modelling can support a Virtual Human Twin (VHT). The current system connects a local clinical lakehouse to an interactive patient dashboard.

**Status: the database and visualisation are connected. The dashboard is ready for the next integration step, but a prediction model is not connected yet.**

This is a patient-specific research prototype contributing towards a VHT. It does not currently simulate a patient's changing anatomy or automatically update predictions from new observations. VR is outside the current scope.

## What works

- Full TCGA-LUAD and TCGA-LUSC case discovery and clinical XML ingestion.
- Patient publications in the local Delta lakehouse, with source provenance and version checks.
- Patient selection and filtering by cohort.
- An optional filter for patients with verified local 3D surfaces.
- A compact clinical summary, including age, recorded gender, stages, histology and follow-up information.
- Expandable clinical source records and provenance details.
- Interactive lung and lesion/nodule surfaces generated from existing DICOM segmentations.
- Clearing the previous patient's surface when switching to someone without imaging.
- Preserving the selected patient, snapshot and 3D camera when a filter changes but the selection remains valid.

A **3D model** means a visualisation surface. A **prediction model** means the statistical or machine-learning model. These are separate components.

## Current data coverage

Coverage from the completed local import on 2 November 2026:

| Cohort | Imported clinical XML | Case-only entries | Total patients |
|---|---:|---:|---:|
| TCGA-LUAD | 522 | 63 | 585 |
| TCGA-LUSC | 504 | 0 | 504 |
| **Total** | **1,026** | **63** | **1,089** |

The import completed with **zero publication failures**. Clinical XML downloads total approximately 42.78 MB.

The dashboard was subsequently confirmed to show **22 patients and 23 matching publication snapshots** with its 3D filter enabled. The underlying imaging export contains 36 annotation sets across 28 imaging studies for 22 patients. A database snapshot, an imaging study and an annotation set are different things; their counts should not be compared as though each represents a new patient or scan.

Case-only entries identify GDC cases without an imported matching clinical XML. They do not establish that no other clinical data exists at GDC. Their missing clinical details are labelled, and they should not be counted as complete survival-model inputs. Even imported XML records require a separate check of usable features and outcome completeness.

These counts describe the current data and local files, rather than permanent cohort sizes.

## Project layout

Keep `Visuals` and `database` beside each other. This README belongs in the project root: the folder containing both of them. The outer folder can have any name and be stored anywhere on your computer.

| Path from the project root | Purpose |
|---|---|
| `Visuals/requirements.txt` | The single dependency file for the current visualisation/database workflow |
| `Visuals/06_lakehouse_dashboard.ipynb` | Main database-backed dashboard |
| `Visuals/08_import_full_cohorts.ipynb` | Discover, download and publish the full cohorts |
| `Visuals/04_prepare_imaging.ipynb` | Prepare supported existing DICOM SEG annotations as surfaces |
| `Visuals/05_download_imaging.ipynb` | Download/restore supported imaging annotations when needed |
| `Visuals/03_patient_visualisation.ipynb` | Earlier local-table dashboard and replay prototype |
| `Visuals/07_publish_patients.ipynb` | Earlier ten-patient sample publisher |
| `Visuals/vht_lakehouse.py` | Database reader, asset checks, clinical summary and patient view |
| `Visuals/vht_lakehouse_browser.py` | Patient/snapshot selection, filtering and view preservation |
| `Visuals/vht_imaging.py` | Interactive 3D imaging panel |
| `Visuals/prepare_imaging.py` | Segmentation-to-surface preparation |
| `Visuals/vht_cohort_index.py` | Read patient/cohort identity from the frozen GDC discovery plan |
| `Visuals/integration_inputs/VHT_Data_Metadata_Export.zip` | Imaging metadata used by the publisher |
| `Visuals/data/` | Local clinical/imaging inputs and prepared assets |
| `database/pyproject.toml` | Coworker's Python database package definition |
| `database/src/lakehouse_poc/lakehouse/full_cohort.py` | Full-cohort discovery, clinical downloads and publication workflow |
| `database/data/raw/gdc/` | Downloaded clinical source files |
| `database/data/full_cohort/` | Saved discovery plan and import reports |
| `database/data/lakehouse_pilot/` | Current local Delta lakehouse, despite its historical `pilot` name |

Notebook numbers reflect development history. They are not a requirement to run every notebook in numerical order. **06 is the current dashboard; 08 imports its full clinical cohort.** The replay shown in 03 is not automatically available in 06.

## Installation

The project requires the database repository as well as the visualisation files. `database/pyproject.toml` must be directly inside `database`, rather than inside an extra ZIP-extraction subfolder.

The latest separate updates to `vht_lakehouse.py` and `vht_lakehouse_browser.py` provide the clinical summary and filter-preservation fix. Retain them when assembling a handoff; older ZIP packages contain earlier versions.

### Existing working environment

If notebooks already run, keep using that environment. Open **PowerShell in the project root** (the folder containing `Visuals` and `database`), then run:

```powershell
Set-Location .\Visuals
py -m pip install -r .\requirements.txt
```

If your terminal is already inside `Visuals`, skip the `Set-Location` line. Install from `Visuals`: the requirements file installs the sibling database package using `-e ../database`. The notebook kernel must use the same Python environment that received the installation.

### New isolated environment

For a new machine, start in the project root and run:

```powershell
py -m venv .venv
Set-Location .\Visuals
& ..\.venv\Scripts\python.exe -m pip install -r .\requirements.txt
& ..\.venv\Scripts\python.exe -m ipykernel install --sys-prefix --name vht-lung --display-name "Python (VHT lung)"
& ..\.venv\Scripts\python.exe -m jupyterlab
```

Select **Python (VHT lung)** in the notebooks. These commands do not require activating a PowerShell script.

The completed user import ran under Python 3.14.3 on Windows. Development checks also ran under Python 3.12 on Linux. The requirements file uses compatible version ranges; it is not an exact environment lockfile.

Maintain **one `Visuals/requirements.txt`**. Add any dependencies required by the eventual model integration there. The current file covers the implemented workflow, not an unseen teammate's training environment.

## Project-relative paths and moving the project

All setup commands above are relative to the project root or `Visuals`; no username, drive letter or OneDrive location is required.

The current notebooks 06 and 08 already derive their paths from the notebook working directory. With the kernel working in `Visuals`, the paths are:

```python
from pathlib import Path

visuals_root = Path.cwd().resolve()  # Working directory: Visuals
project_root = visuals_root.parent
database_repo = project_root / "database"
lakehouse_root = database_repo / "data" / "lakehouse_pilot"
asset_root = visuals_root
```

Start JupyterLab from `Visuals` and keep the kernel's working directory there. In an IDE, check `Path.cwd()` if a notebook cannot find its files. Calling `.resolve()` or printing a path will display the location on the current computer; that does not mean the location is hardcoded.

To move the project or share it with a teammate:

1. Keep the `Visuals` and `database` folders together, including the data needed for the intended demo.
2. Create a local Python environment and install `Visuals/requirements.txt` on the destination machine. Do not rely on a copied `.venv` or an old editable database-package installation after moving the folder.
3. Launch JupyterLab from `Visuals`, select the intended kernel, and open 06.

## Running the project

### Fresh checkout: 08 → 05 → 04 → 06

Install the single requirements file, start JupyterLab from `Visuals`, and run each
notebook's cells from top to bottom:

1. **08:** discover the cohorts, download clinical XML and publish patient snapshots.
2. **05:** download the selected existing DICOM SEG annotations (`selection_mode = "bundled"`).
3. **04:** prepare and verify the 3D surfaces.
4. **06:** open the dashboard.

The imaging steps read patient/cohort identity from
`database/data/full_cohort/plan.json`, created by 08. They do not require the legacy
`Visuals/data/luad/patient_baseline.csv` or any train/validation split. Both LUAD and
LUSC cases are supported; case-only patients are not excluded from imaging.

Keep `Visuals/SOURCE_INVENTORY.json` and
`Visuals/integration_inputs/VHT_Data_Metadata_Export.zip` in the checkout. The
inventory identifies the bundled annotations; the ZIP supplies their published
metadata. Downloaded data, generated surfaces and lakehouse tables remain ignored
by Git. A fresh checkout therefore needs network access for downloads.

Clinical-only use needs **08 → 06**. With existing clinical and imaging data, open
**06** directly. Notebooks 03 and 07 are not prerequisites. The old 03 workflow
still needs its original CSVs; this change does not recreate its replay inputs.

If 08 uses a non-default plan location, set the same `plan_path` in 05 and 04.
An existing plan can be reused without downloading all clinical files again.
The default order completes 08 first, although only its Discover step is required
for the imaging patient lookup.

### Normal dashboard use

1. Start JupyterLab from `Visuals`.
2. Open `06_lakehouse_dashboard.ipynb` and run its cells.
3. Select a patient. If several publications exist, explicitly select a snapshot.
4. Use the cohort filter or enable **Only patients with verified local 3D models**.
5. Expand **Clinical source records** or the provenance panel when more detail is needed.

You do not need to rerun downloads or publication every time you open the dashboard. After replacing Python modules, restart the notebook kernel before running it again.

Filter changes preserve the loaded view when it still matches. **Refresh patients** deliberately rereads the database and rechecks local availability; use it after data or files change.

### First clinical import or resuming an import

Open `08_import_full_cohorts.ipynb` and run its cells in order:

1. **Discover:** save the full GDC case list and clinical file metadata.
2. **Download:** retrieve clinical XML; reuse files whose size/checksum already match.
3. **Publish:** create patient snapshots in the lakehouse.
4. **Review:** inspect the publication summary and any failures.

Discovery reuses its saved plan. For an intentional metadata refresh or a different cohort selection, choose a new `plan_path` before discovery. Keep the previous plan for reproducibility.

Downloads use up to four concurrent requests. Publication remains single-writer and commits patient snapshots individually. It is not one transaction for the entire cohort. Unchanged inputs, code and environment reuse identical publications; changed inputs or versions can create another snapshot.

The reports in `database/data/full_cohort/` are:

- `plan.json`: frozen GDC case and file metadata.
- `download_report.json`: per-patient download status.
- `publication_report.json`: publication status, clinical availability, counts and errors.

### Imaging preparation

After 08 has created the cohort plan, if source segmentations are already present, run **04** to prepare them. Use **05**, then **04**, when restoring missing source files or acquiring supported additional annotations.

The pipeline prepares surfaces from existing segmentations; it does not automatically segment new CT scans. The current surface display does not require full CT/PET volumes or a running 3D Slicer installation.

The database publishes imaging metadata references while the dashboard resolves files under `Visuals`. If a new annotation is absent from `VHT_Data_Metadata_Export.zip`, update that metadata export and publish again. Preparing an unrelated new local mesh alone does not add it to an existing database snapshot.

## Reading the dashboard correctly

- Clinical and pathological stages remain separate. One does not silently fill in the other.
- Different source values remain visible. The summary does not infer a latest vital status from record order.
- Missing values retain their source explanation when available.
- Follow-up record counts are not necessarily counts of dated visits.
- Last-follow-up and last-known-alive offsets retain their field meanings. They do not timestamp every other field in the record.
- Imaging dates have not been aligned with clinical follow-up days. The 3D scene is a separate scan context, not a reconstruction of the patient's current anatomy.
- Nodules retain their source label; they are not automatically called malignant tumours.
- Missing imaging does not mean that a patient has no tumour.
- A publication snapshot is a version of the stored patient data. It is not automatically a clinical observation at a particular time.

The current dashboard does not provide survival predictions or disease-state replay from the lakehouse projection.

## Connecting the prediction model — next development step

The patient selection, clinical data connection and visualisation are in place. What remains is the model-output interface and its display.

**The interface below is a proposal, not implemented functionality.** The current adapter deliberately rejects a publication with non-empty `predictions`, because its prediction format has not yet been agreed. Dropping a prediction file into the project or editing an existing bundle will not connect the model.

### Suggested first integration

Start with a manual export from the teammate's model: predictions for a few identifiable patients, plus model and input provenance. A JSON file is sufficient for an initial integration; an online model service is not required.

| Information | Purpose |
|---|---|
| `prediction_id` | Identify the prediction independently of the patient |
| `patient_id`, `cohort_id` | Match the output to the correct TCGA patient and cohort |
| `input_bundle_id` | Identify the exact database snapshot used as the source |
| Model name and version | Identify the fitted model, not only the algorithm family |
| Endpoint | State what is predicted, such as overall survival |
| Prediction type | Distinguish a survival curve, probability at a horizon, or relative-risk score |
| Baseline or updated prediction | Explain whether follow-up information was used |
| Prediction day and input cutoff | Explain the clinical time of prediction and the information allowed as input |
| Time origin, units and horizon reference | Distinguish time from diagnosis from time after an updated prediction |
| Prediction values | Supply the curve points, horizon probability or precisely defined score |
| Availability status/reason | Explain why no prediction was produced for a patient |

Keep generation timestamps separate from clinical time. Generating a file today does not make its prediction a new clinical observation.

For example, this is a **synthetic illustration only**, not a model result or a supported loader format:

```json
{
  "schema_version": 1,
  "prediction_id": "example-prediction-001",
  "patient_id": "EXAMPLE-PATIENT-NOT-REAL",
  "cohort_id": "TCGA-LUAD",
  "input_bundle_id": "replace-with-the-actual-input-bundle-id",
  "model": {"name": "CoxPH", "version": "example-baseline-v1"},
  "endpoint": "overall_survival",
  "prediction_type": "survival_curve",
  "prediction_mode": "baseline",
  "prediction_day": 0,
  "input_cutoff_day": 0,
  "time_origin": "initial_pathological_diagnosis",
  "horizon_reference": "prediction_day",
  "time_unit": "days",
  "status": "ok",
  "survival_curve": {
    "times": [0, 365, 730],
    "probabilities": [1.0, 0.8, 0.6]
  }
}
```

The team should confirm the actual model's endpoint, feature definitions and timing before adopting a schema. Keep the feature list and input/preprocessing version with the model output or its linked metadata. A bundle may contain later outcomes: its ID records provenance, but does not by itself establish that the model used only information available at the prediction time.

### Integration work to implement

1. Agree on the output fields and obtain real example outputs for a few patients.
2. Add an output reader and validation for patient/cohort/snapshot identity, units and value ranges.
3. Add a prediction panel with a survival curve or the actual type of output supplied by the model.
4. Display endpoint, model version, prediction timing and missing-prediction explanations.
5. If predictions are stored in Delta, add a defined prediction table/publication interface. Preserve immutable existing bundles rather than changing their JSON in place.
6. Check switching between patients, missing predictions, multiple prediction versions and mismatched IDs.

For survival curves, validate increasing time coordinates, probabilities between zero and one, and non-increasing survival probabilities. A relative-hazard score is not a death probability and needs a clearly stated reference.

A baseline prediction must remain labelled as baseline. Updated predictions require a model and preprocessing pipeline that support the newer observations; the dashboard cannot make a baseline model dynamic just by moving a timeline control. Display a recalculation only when a new model output has actually been produced from the permitted inputs.

Start with model integration for clinical records. Imaging availability should not become a requirement unless the model explicitly uses imaging features.

## Validation and troubleshooting

The full import was confirmed on the user's machine: 1,089 published patients and zero failures. Local 3D coverage and clearing the previous model were manually checked. The filter-preservation change was also confirmed by the user.

The latest clinical-summary update passed 36 development checks spanning summary logic, patient selection, filters and database/imaging connection, plus checks with four real patients. These development checks include checks beyond the tests distributed in the earlier handoff packages.

Useful manual checks after changing the dashboard:

- With filters off, confirm the expected patient count; check LUAD and LUSC separately.
- Compare a summary value with its expanded source record.
- Check a case-only patient and a patient with a missing stage.
- Switch from a patient with imaging to one without it; the previous surface must disappear.
- Rotate a surface and toggle a matching filter; the camera and selected snapshot should remain unchanged.
- Use Refresh patients after adding or removing local assets.

| Problem | Check |
|---|---|
| Missing Python module | Install the single requirements file using the interpreter selected by the notebook kernel |
| `pip` is not recognised in PowerShell | Use `py -m pip`; `%pip` belongs inside a notebook cell |
| Only the original patient/sample appears | Confirm 08 completed and 06 points to the same `database/data/lakehouse_pilot` directory |
| Patient selected but no view | Select a snapshot if more than one publication exists |
| No local 3D model | Check `asset_root`, preparation reports and the published annotation's referenced files |
| New Python changes do not appear | Restart the kernel and run 06 again |
| GDC/network download failure | Rerun the download cell; already verified downloads are reused |
| Writer-lock error | Confirm the recorded publisher process has stopped before removing a stale `.writer.lock`; never remove an active writer's lock |
| A model output is not displayed | Prediction integration is not implemented yet; use the proposed interface section above |

You may share the local data separately to avoid repeat downloads. For a code-only checkout, follow **08 → 05 → 04 → 06** to rebuild the clinical database and restore the supported imaging assets. Existing metadata checksums remain enforced: a mismatched regenerated file must be investigated, not accepted by disabling verification.

## Data sources

- [GDC TCGA-LUAD](https://portal.gdc.cancer.gov/projects/TCGA-LUAD)
- [GDC TCGA-LUSC](https://portal.gdc.cancer.gov/projects/TCGA-LUSC)
- [NCI Imaging Data Commons](https://portal.imaging.datacommons.cancer.gov/)
- [The Cancer Imaging Archive](https://www.cancerimagingarchive.net/)

Use the saved source identifiers, file checksums, discovery plan and imaging export to describe the exact project data in the semester report.
