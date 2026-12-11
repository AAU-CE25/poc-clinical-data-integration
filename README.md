# Lung cancer patient visualisation — VHT research prototype

This semester project explores evolving, cutoff-specific patient representations towards Virtual Human Twins (VHTs). The research dashboard reconstructs recorded evidence, exposes how a policy changes eligibility, and preserves results for later comparison. The existing clinical lakehouse, imaging and archived model outputs supply related context.

**Start with the [VHT research handover](docs/vht/README.md)** for setup, source and asset requirements, T7 reproduction, and the E3/E4 handovers. Run `python -m streamlit run Visuals/vht_app.py --server.address 127.0.0.1` from the repository root using the project environment. Notebook 09 republishes the packaged diagnosis-origin survival outputs.

**Model library update (7 December 2026):** the dashboard now includes 12 selectable modules: the existing survival integration and 11 additional models. Filter by organ/task, inspect inputs and prepare downloadable requests even without a dataset. New model runtimes are explicitly pending; selecting a model does not execute it. See [MODEL_LIBRARY.md](MODEL_LIBRARY.md) for startup, scope and the adapter handoff.

For a code-only demonstration, install `Visuals/requirements-catalog.txt` and open **Research resources → Computational model catalogue**. The catalogue describes prospective integrations and supports draft requests. Archived diagnosis-origin Cox curves are available for qualifying real LUAD patients under **Patient workspace → TCGA publications → Models and outputs**.

The **Patient workspace → I3LUNG** route is independent of the TCGA database. Select a subject to inspect derived features and recorded outcomes, or open **Models and outputs** for the released MLEF scores and the model request catalogue.

This is a patient-specific research prototype contributing towards a VHT. It does not currently simulate a patient's changing anatomy or automatically update predictions from new observations.

## What works

- Full TCGA-LUAD and TCGA-LUSC case discovery and clinical XML ingestion.
- Patient publications in the local Delta lakehouse, with source provenance and version checks.
- Patient selection and filtering by cohort.
- An optional filter for publications declaring 3D assets, with local verification before rendering.
- A compact clinical summary, including age, recorded gender, stages, histology and follow-up information.
- Expandable clinical source records and provenance details.
- Interactive lung and lesion/nodule surfaces generated from existing DICOM segmentations.
- Clearing the previous patient's surface when switching to someone without imaging.
- Versioned overall-survival curves and 365/730-day probabilities for supported LUAD patients.
- Held-out validation outputs distinguished from additional inference and missing inputs.
- Linked 2D and 3D imaging, four-panel MPR, lesion navigation and illustrative prediction/uncertainty views.

A **3D model** means a visualisation surface. A **prediction model** means the statistical or machine-learning model. These are separate components.

## Current data coverage

Coverage from the completed local import on 2 November 2026:

| Cohort | Imported clinical XML | Case-only entries | Total patients |
|---|---:|---:|---:|
| TCGA-LUAD | 522 | 63 | 585 |
| TCGA-LUSC | 504 | 0 | 504 |
| **Total** | **1,026** | **63** | **1,089** |

The import completed with **zero publication failures**. Clinical XML downloads total approximately 42.78 MB.

The earlier notebook dashboard was confirmed to show **22 patients and 23 matching publication snapshots** with its verified-asset filter enabled. The underlying imaging export contains 36 annotation sets across 28 imaging studies for 22 patients. A database snapshot, an imaging study and an annotation set are different things; their counts should not be compared as though each represents a new patient or scan.

Case-only entries identify GDC cases without an imported matching clinical XML. They do not establish that no other clinical data exists at GDC. Their missing clinical details are labelled, and they should not be counted as complete survival-model inputs. Even imported XML records require a separate check of usable features and outcome completeness.

These counts describe the current data and local files, rather than permanent cohort sizes.

## Project layout

Keep `Visuals`, `database` and `ML` beside each other. This README belongs in their parent folder, which can have any name and location.

| Path from the project root | Purpose |
|---|---|
| `Visuals/requirements.txt` | The single dependency file for the current visualisation/database workflow |
| `Visuals/vht_app.py` | Main Streamlit dashboard |
| `Visuals/legacy/` | Earlier notebook interfaces and their supporting modules |
| `Visuals/tests/` | Visualization regression tests |
| `Visuals/09_connect_survival_model.ipynb` | Validate/publish survival outputs and inspect coverage |
| `Visuals/legacy/vht_predictions.py` | Read-only survival panel |
| `ML/` | Preserved model, validated exports, integration checks |
| `INTEGRATION.md` | Completed integration, data contract and team handoff |
| `Visuals/08_import_full_cohorts.ipynb` | Discover, download and publish the full cohorts |
| `Visuals/04_prepare_imaging.ipynb` | Prepare supported existing DICOM SEG annotations as surfaces |
| `Visuals/05_download_imaging.ipynb` | Download/restore supported imaging annotations when needed |
| `Visuals/legacy/03_patient_visualisation.ipynb` | Earlier local-table dashboard and replay prototype |
| `Visuals/vht_lakehouse.py` | Database reader, asset checks, clinical summary and patient view |
| `Visuals/legacy/vht_lakehouse_browser.py` | Patient/snapshot selection, filtering and view preservation |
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

Notebook numbers reflect development history. They are not a requirement to run every notebook in numerical order. **Streamlit is the current dashboard; 08 imports its full clinical cohort.** The retired notebook interfaces remain in Visuals/legacy.

## Installation

The project requires the database repository as well as the visualisation files. `database/pyproject.toml` must be directly inside `database`, rather than inside an extra ZIP-extraction subfolder.

For the current visualization architecture, evaluation and setup, see [Visuals/VISUALIZATION.md](Visuals/VISUALIZATION.md) and [Visuals/STANDALONE.md](Visuals/STANDALONE.md).

### Existing working environment

If notebooks already run, keep using that environment. To install/update the project's dependencies, run this in **PowerShell from the project root**:

```powershell
Set-Location .\Visuals
python -m pip install -r .\requirements.txt
```

If your terminal is already inside `Visuals`, skip the `Set-Location` line. The requirements file installs the sibling database package using `-e ../database`. The notebook kernel must use the same Python environment that received the installation.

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

Use **`Visuals/requirements.txt`** for the full dashboard, publication and integration checks. `Visuals/requirements-catalog.txt` is a smaller alternative for the model library alone; it does not install imaging or database tooling. Prediction display reads validated JSON/Delta, so no additional ML dependency or executable model loading is needed. Rebuilding the model export uses the separately preserved Python 3.12 training dependencies in `ML/survival_demo/requirements.txt`; see `INTEGRATION.md`.

## Project-relative paths and moving the project

All setup commands above are relative to the project root or `Visuals`; no username, drive letter or OneDrive location is required.

Notebook 08 and the legacy notebook 06 derive their paths from the notebook working directory. With the kernel working in `Visuals`, the paths are:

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

1. Keep the `Visuals`, `database` and `ML` folders together, including the data needed for the intended demo.
2. Create a local Python environment and install `Visuals/requirements.txt` on the destination machine. Do not rely on a copied `.venv` or an old editable database-package installation after moving the folder.
3. Launch JupyterLab from `Visuals`, select the intended kernel, run 09 if predictions are not yet published, and launch the Streamlit dashboard.

## Running the project

### Fresh checkout: 08 → 05 → 04 → 09 → Streamlit

Install the single requirements file, start JupyterLab from `Visuals`, and run each
notebook's cells from top to bottom:

1. **08:** discover the cohorts, download clinical XML and publish patient snapshots.
2. **05:** download the selected existing DICOM SEG annotations (`selection_mode = "bundled"`).
3. **04:** prepare and verify the 3D surfaces.
4. **09:** validate and publish the supplied survival predictions.
5. **10 (optional):** restore referenced source scans for demo patients; ensure the registration fixed CT is also present.
6. Launch `python -m streamlit run vht_app.py`.

The imaging steps read patient/cohort identity from
`database/data/full_cohort/plan.json`, created by 08. They do not require the legacy
`Visuals/data/luad/patient_baseline.csv` or any train/validation split. Both LUAD and
LUSC cases are supported; case-only patients are not excluded from imaging.

Keep `Visuals/SOURCE_INVENTORY.json` and
`Visuals/integration_inputs/VHT_Data_Metadata_Export.zip` in the checkout. The
inventory identifies the bundled annotations; the ZIP supplies their published
metadata. Downloaded clinical XML, DICOM segmentations, generated surfaces and lakehouse tables remain ignored by Git. The small, frozen ML source archive and exported research results are included separately under `ML` for reproducibility. A fresh checkout therefore needs network access for downloads.

Without imaging, use **08 → 09 → Streamlit** for clinical data and survival predictions, or **08 → Streamlit** for clinical data alone. With existing clinical, imaging and published prediction data, launch Streamlit directly. Legacy notebooks are not prerequisites. The old 03 workflow
still needs its original CSVs; this change does not recreate its replay inputs.

If 08 uses a non-default plan location, set the same `plan_path` in 05 and 04.
An existing plan can be reused without downloading all clinical files again.
The default order completes 08 first, although only its Discover step is required
for the imaging patient lookup.

### Normal dashboard use

1. Activate the project environment and change to `Visuals`.
2. Run `python -m streamlit run vht_app.py`.
3. Select a patient. If several publications exist, explicitly select a snapshot.
4. Use the cohort filter or enable **Only publications declaring 3D assets**.
5. Expand **Clinical source records** or the provenance panel when more detail is needed.

You do not need to rerun downloads or publication every time you open the dashboard. After replacing Python modules, restart Streamlit.

Use **Refresh publications** after data or files change. The declared-asset filter alone does not establish local availability; the selected publication reports verified assets.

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

The dashboard now displays supported LUAD survival predictions from a separate versioned Gold table. Disease-state replay remains unavailable from the lakehouse projection.

## Connected survival model

The integration is implemented; see [INTEGRATION.md](INTEGRATION.md) for the complete handoff. The shared data ZIP contains `gold/survival_predictions`; a code-only Git checkout must create this table by running 09 after clinical publication. Notebook **09** validates and republishes `ML/exports/survival_predictions.json` idempotently.

| Prediction availability | Patients |
|---|---:|
| LUAD: stored out-of-fold curves from internal validation | 509 |
| LUAD: additional final-model inference, excluded from training and not evaluated | 13 |
| LUAD: insufficient clinical input data | 63 |
| LUSC: model outside its validation cohort | 504 |

The display includes 365/730-day overall-survival probabilities, a sampled curve, output version, missing inputs and source identity. With multiple output versions, selection is explicit. Probabilities are anchored to recorded diagnosis and describe a retrospective research estimate; they are not probabilities from today or from the selected scan.

Predictions use the original model's clinical TSV snapshot. `input_bundle_id`, `prediction_day` and `input_cutoff_day` are null, and `view_binding` is `patient_identity_only`. The selected XML publication is display context, not a falsely asserted inference source. Existing `patient_bundles` remain unchanged with `predictions: null`; the reader intentionally continues to reject unsupported embedded prediction payloads.

There is no automatic inference on newly imported XML, dynamic anatomy prediction, imaging predictor or clinical validation claim. The ML component, database and viewer now have a working versioned interface on which to build those separately justified extensions.

## Validation and troubleshooting

The full import was confirmed on the user's machine: 1,089 published patients and zero failures. Local 3D coverage and clearing the previous model were manually checked. The filter-preservation change was also confirmed by the user.

The latest clinical-summary update passed 36 development checks spanning summary logic, patient selection, filters and database/imaging connection, plus checks with four real patients. These development checks include checks beyond the tests distributed in the earlier handoff packages.

Useful manual checks after changing the dashboard:

- With filters off, confirm the expected patient count; check LUAD and LUSC separately.
- Compare a summary value with its expanded source record.
- Check a case-only patient and a patient with a missing stage.
- Switch from a patient with imaging to one without it; the previous surface must disappear.
- Rotate a surface and toggle a matching filter; the camera and selected snapshot should remain unchanged.
- Use Refresh publications after adding or removing local assets.

| Problem | Check |
|---|---|
| Missing Python module | Install the single requirements file using the interpreter selected by the notebook kernel |
| `pip` is not recognised in PowerShell | Use `py -m pip`; `%pip` belongs inside a notebook cell |
| Only the original patient/sample appears | Confirm 08 completed and the dashboard points to the same `database/data/lakehouse_pilot` directory |
| Patient selected but no view | Select a snapshot if more than one publication exists |
| No local 3D model | Check `asset_root`, preparation reports and the published annotation's referenced files |
| New Python changes do not appear | Restart Streamlit |
| GDC/network download failure | Rerun the download cell; already verified downloads are reused |
| Writer-lock error | Confirm the recorded publisher process has stopped before removing a stale `.writer.lock`; never remove an active writer's lock |
| A model output is not displayed | Check the panel explanation, cohort, output version, and run notebook 09; only the supplied LUAD outputs are supported |

Keep the downloaded data, prepared surfaces and publication reports when handing the project to another group member. A code-only copy is insufficient to reproduce the existing local imaging views without downloading and preparing their source assets.

## Data sources

- [GDC TCGA-LUAD](https://portal.gdc.cancer.gov/projects/TCGA-LUAD)
- [GDC TCGA-LUSC](https://portal.gdc.cancer.gov/projects/TCGA-LUSC)
- [NCI Imaging Data Commons](https://portal.imaging.datacommons.cancer.gov/)
- [The Cancer Imaging Archive](https://www.cancerimagingarchive.net/)

Use the saved source identifiers, file checksums, discovery plan and imaging export to describe the exact project data in the semester report.
