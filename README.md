# Exploring Evolving Patient Representations for Virtual Human Twins

**Interactive reconstruction and distributed replay of lung cancer records**

Semester project — MSc Computer Engineering, Aalborg University · Big Data Engineering in Practice.

This research prototype explores how patient-specific representations can be reconstructed, inspected and updated as clinical evidence evolves. Using lung cancer data, it combines cutoff-specific patient states, evidence eligibility, reproducible computational outputs, interactive visualisation and cohort-level processing.

The existing clinical lakehouse, anatomical visualisations and archived survival predictions provide supporting context. The principal engineering contribution is reproducible patient-state reconstruction and replay, rather than a new database technology or clinical prediction model.

**Research use only.** This is a step towards Virtual Human Twins (VHTs), not a clinically validated or continuously synchronised digital twin.

## Getting started

Start with the [VHT research handover](docs/vht/README.md) for detailed setup, required data and assets, evaluation protocols and reproduction instructions. The consolidated implementation is on `main`.

### Run the application

If the project environment is already installed, run from the repository root:

```powershell
python -m streamlit run Visuals/vht_app.py --server.address 127.0.0.1
```

Open <http://127.0.0.1:8501> (or the address printed by Streamlit).

### Fresh installation (Windows / PowerShell)

From the repository root, using an installed compatible Python version:

```powershell
py -m venv .venv
Push-Location Visuals
& ..\.venv\Scripts\python.exe -m pip install -r requirements.txt
Pop-Location
& .\.venv\Scripts\python.exe -m streamlit run Visuals/vht_app.py --server.address 127.0.0.1
```

The requirements file installs the sibling database package through `-e ../database`, so install it from `Visuals`. Keep `Visuals`, `database` and `ML` together. The project has been exercised on Windows with Python 3.13 and 3.14; dependency versions are ranges, not an exact environment lock.

The synthetic fixture and bundled LUAD follow-up archive support patient replay without rebuilding the clinical lakehouse or downloading imaging. TCGA publications, anatomical views and I3LUNG require the corresponding local assets. See the [setup and asset requirements](docs/vht/README.md) before attempting the full workflow.

To keep demonstration runs separate from experimental records, optionally set a fresh replay store before starting Streamlit:

```powershell
$env:VHT_REPLAY_ROOT = Join-Path (Get-Location).Path "data/vht-demo-$(Get-Date -Format 'yyyyMMdd-HHmmss')"
```

## Research direction

The project investigates four related questions, evaluated through E1–E4. The full research questions and their rationale are in [research-direction.md](docs/vht/research-direction.md).

| Evaluation | Focus | Status as of 11 December 2026 |
|---|---|---|
| E1 | Reproducible state reconstruction and immutable execution history | Formal T7 evaluation completed |
| E2 | Effects of evidence availability, timing and eligibility policies | Formal T7 evaluation completed |
| E3 | Interpretation through coordinated versus tabular presentation | Interface and protocol prepared; formal evaluation pending |
| E4 | Cost and performance of selective and distributed replay | Functional feasibility demonstrated; formal benchmarking pending |

Independent verification remains outstanding. See the [evaluation plan](docs/vht/evaluation-plan.md), [development status](docs/vht/development-status.md) and [review sign-off](docs/vht/review-signoff.md).

## What the prototype supports

### Patient workspace

- Reconstruct a patient state at a selected clinical cutoff using recorded follow-up observations.
- Inspect supporting evidence, its age, missing values and conflicts; compare unrestricted and maximum-age eligibility policies.
- Explicitly issue a recorded-status persistence forecast when eligible and compare it with a later usable recorded observation.
- Preserve issued runs and subsequent comparisons with their input identities, evidence revisions, model and policy provenance.
- Use a separate synthetic fixture to investigate delayed arrivals, corrections and conflicting observations without presenting them as real patient events.
- Inspect active and pinned states, using coordinated or tabular presentation.
- Explore versioned TCGA clinical publications, study-specific CT/PET anatomy, archived survival outputs and separately sourced I3LUNG results where available.

Cutoff-restricted replay is distinct from explicit retrospective review, which can expose information outside the selected cutoff. Clinical event time is not the same as the time data became available to a hospital; real TCGA replay is retrospective, while arrival timing is explicitly simulated in the synthetic fixture.

### Cohort research

Apply the same reconstruction and eligibility rules across the LUAD roster and drill down into individual patients. Full replay recomputes all patients; selective replay reuses compatible results for unchanged patients and recomputes affected ones.

The same reconstruction kernel supports sequential execution, local multiprocessing, same-host HTTP workers and workers on two physical hosts. A coordinator divides the work into patient batches, validates returned results and publishes a complete generation. The distributed path uses lightweight Python infrastructure rather than Spark.

Equivalent canonical results have been demonstrated across execution modes. This establishes functional feasibility, not a general speedup. See [distributed execution](experiments/vht_replay/distributed.md) and the [E4 handover](docs/vht/handover-e4.md).

### Research resources

The computational model catalogue contains 12 entries: the existing survival integration and 11 prospective model integrations. It supports inspecting inputs and preparing draft requests. Selecting a prospective model does not execute it. See [MODEL_LIBRARY.md](MODEL_LIBRARY.md).

For a catalogue-only installation, use `Visuals/requirements-catalog.txt` instead of the full requirements file. It does not install imaging or database tooling.

## Architecture

The existing Bronze/Silver/Gold clinical lakehouse remains a supporting data infrastructure. The replay subsystem reads the frozen LUAD follow-up archive directly and maintains its own lightweight JSON-based record store. It is not a replacement for the lakehouse or a fully integrated temporal extension of its publication pipeline.

```mermaid
flowchart LR
    A[LUAD follow-up archive] --> R[Patient replay kernel]
    S[Synthetic observations and arrivals] --> R
    R --> P[State and eligibility]
    P --> F[Explicit forecast and later comparison]
    F --> H[Persistent run and evaluation records]
    R --> C[Cohort coordinator]
    C --> W[Local or HTTP workers]
    W --> C
    C --> G[Validated cohort generations]
    P --> U[Research dashboard]
    H --> U
    G --> U
    L[Clinical lakehouse publications] --> U
    I[Study-specific imaging] --> U
    M[Archived model outputs and I3LUNG] --> U
```

See [architecture.md](docs/vht/architecture.md) and [system-contracts.md](docs/vht/system-contracts.md) for component boundaries and execution contracts.

## Data and coverage

### Clinical publication infrastructure

The completed local TCGA import on 2 November 2026 reported the following coverage, with zero publication failures:

| Cohort | Imported clinical XML | Case-only entries | Total patients |
|---|---:|---:|---:|
| TCGA-LUAD | 522 | 63 | 585 |
| TCGA-LUSC | 504 | 0 | 504 |
| **Total** | **1,026** | **63** | **1,089** |

Case-only entries are discovered cases without a matching imported XML, not evidence that no other clinical data exists. A publication is a versioned stored representation, not a dated clinical event. These counts describe the recorded local import, not permanent cohort sizes.

### Patient replay and imaging

The separate bundled LUAD follow-up archive covers 585 patients. The feasibility audit identified 458 patients with an unambiguous dated recorded tumour-status observation and 258 with at least two such observation days. These are replay eligibility figures, not the XML import counts.

The bundled imaging inventory describes 36 annotation sets across 28 studies for 22 patients. The viewer prepares surfaces from existing DICOM segmentations and supports linked 2D/3D views, multiplanar reconstruction and lesion navigation when the required assets are available. Imaging study dates and clinical follow-up offsets are not established as aligned; serial annotations do not by themselves establish lesion correspondence or biological progression.

I3LUNG is a separate data source with its own subject identity, derived features, recorded outcomes and released model outputs. It is not joined to TCGA patients.

See [data and feasibility](docs/vht/data-and-feasibility.md) for source definitions and coverage limitations.

### Archived survival outputs

The earlier diagnosis-origin survival integration is retained as contextual information. The packaged export contains 509 LUAD out-of-fold predictions, 13 additional final-model inferences without held-out evaluation and 63 LUAD cases with insufficient inputs. LUSC is outside the model's validation cohort.

These outputs use the original clinical TSV source and are linked to XML publications by patient identity, not by an asserted shared inference snapshot. They are not updated Cox predictions from newly arriving follow-up observations. Notebook 09 validates and republishes them into the separate versioned Gold prediction table. See [INTEGRATION.md](INTEGRATION.md).

## Evaluation and reproducibility

E1 and E2 were evaluated using T7 against the frozen implementation at `c2ecc315da8c6392692bf156704587ae478b1f12`. The formal evaluator and aggregate outputs are preserved in Git; detailed local records remain outside the repository. The consolidated `main` retains the original commit history.

The E2 fixed-day results include:

| Clinical cutoff | Maximum evidence age | Issued / roster | Later usable target / issued | Agreement / matched |
|---|---|---:|---:|---:|
| 180 days | Unlimited | 191/585 | 138/191 | 104/138 (75.36%) |
| 180 days | 180 days | 191/585 | 138/191 | 104/138 (75.36%) |
| 365 days | Unlimited | 260/585 | 160/260 | 125/160 (78.13%) |
| 365 days | 180 days | 83/585 | 38/83 | 31/38 (81.58%) |

The stricter policy changes which patients receive forecasts; it does not improve the underlying persistence model. Agreement is conditional on both issuance and a later usable recorded target, not a measure of clinical predictive accuracy or fixed-horizon survival. The evidence-age subgroup results are not monotonic.

- [T7 protocol and reproduction](experiments/vht_replay/t7.md)
- [Aggregate results, tables and figures](experiments/vht_replay/t7_aggregate_results/README.md)
- [E3 interaction evaluation handover](docs/vht/handover-e3.md)
- [E4 distributed evaluation handover](docs/vht/handover-e4.md)
- [Independent verification](docs/vht/independent-verification.md)

## Full clinical and imaging setup

The full publication and imaging workflow is separate from the bundled patient replay demonstration. Run notebooks from `Visuals` using the same Python environment as the application. For a fresh local publication setup:

1. `08_import_full_cohorts.ipynb` — discover, download and publish clinical XML.
2. `05_download_imaging.ipynb` — obtain the selected existing DICOM SEG annotations (`selection_mode = "bundled"`).
3. `04_prepare_imaging.ipynb` — prepare and verify surfaces.
4. `09_connect_survival_model.ipynb` — validate and publish archived survival outputs.
5. `10_source_imaging.ipynb` — restore referenced source scans for supported imaging demonstrations as required.

For clinical publications alone, use 08; add 09 for archived predictions. The detailed requirements for the serial CT/PET evaluation cases are in the [research handover](docs/vht/README.md) and [E3 handover](docs/vht/handover-e3.md). Existing local imports can be reused; there is no need to rerun downloads on each launch. Use the same `plan_path` for 08, 05 and 04 if changing the default discovery plan location.

To launch JupyterLab after installing the full requirements, from the repository root:

```powershell
Push-Location Visuals
& ..\.venv\Scripts\python.exe -m ipykernel install --sys-prefix --name vht-lung --display-name "Python (VHT lung)"
& ..\.venv\Scripts\python.exe -m jupyterlab
```

Select the **Python (VHT lung)** kernel and keep notebook working directories in `Visuals`. See [standalone setup](Visuals/STANDALONE.md), [visualisation documentation](Visuals/VISUALIZATION.md) and [database documentation](database/README.md).

Downloaded XML, DICOM data, prepared surfaces, lakehouse tables and replay records are generally Git-ignored. A fresh clone therefore does not contain every local asset. Preserve local data when moving the project and recreate the virtual environment on the destination machine. Keep `Visuals/SOURCE_INVENTORY.json` and `Visuals/integration_inputs/VHT_Data_Metadata_Export.zip` in the checkout.

## Repository layout

| Path | Purpose |
|---|---|
| [`Visuals/`](Visuals/) | Streamlit research interface, imaging preparation and notebooks |
| [`Visuals/vht_app.py`](Visuals/vht_app.py) | Application entry point |
| [`Visuals/tests/`](Visuals/tests/) | Interface and imaging regression tests |
| [`database/src/lakehouse_poc/vht_replay/`](database/src/lakehouse_poc/vht_replay/) | Reconstruction, execution records, cohort replay, coordinator and workers |
| [`database/src/lakehouse_poc/lakehouse/`](database/src/lakehouse_poc/lakehouse/) | Existing clinical integration and publication infrastructure |
| [`database/tests/`](database/tests/) | Data infrastructure and replay regression tests |
| [`ML/`](ML/) | Archived survival models, source archive, exported outputs and model catalogue |
| [`experiments/vht_replay/`](experiments/vht_replay/) | Reference cases, experimental protocols, evaluators and aggregate results |
| [`docs/vht/`](docs/vht/) | Research direction, architecture, handovers, verification and report plan |
| `Visuals/data/`, `database/data/`, `data/` | Local assets and experimental stores (generally ignored) |

Legacy notebook interfaces are retained in `Visuals/legacy/` and are not prerequisites for the current Streamlit workspace.

## Project documentation

| Document | Purpose |
|---|---|
| [Research handover](docs/vht/README.md) | Main documentation index and setup |
| [Research direction](docs/vht/research-direction.md) | Research questions and project scope |
| [Architecture](docs/vht/architecture.md) | System design and component responsibilities |
| [System contracts](docs/vht/system-contracts.md) | Evidence, state, execution and record contracts |
| [Evaluation plan](docs/vht/evaluation-plan.md) | E1–E4 research methods |
| [Report revision plan](docs/vht/report-revision-plan.md) | Report structure and integration of contributions |
| [Limitations](docs/vht/limitations.md) | Boundaries of supported claims |

For development, use focused feature branches from `main`. Preserve the frozen implementation and experiment inputs when reproducing existing results; do not silently replace experimental evidence after changing the implementation.

## Limitations

- Real clinical replay reconstructs recorded evidence retrospectively; it does not establish historical data availability or real-time hospital synchronisation.
- The executable persistence baseline predicts the next usable recorded status, not clinical disease progression at a fixed horizon. New survival model runtimes and automatic follow-up-driven Cox recalculation are not implemented.
- Imaging is study-specific context based on existing annotations. The prototype does not simulate changing anatomy or establish matched lesions across studies.
- Distributed execution has been functionally verified on two physical hosts, but general scalability and performance benefits remain to be evaluated.
- No clinical validation, treatment recommendation or patient-specific medical decision support is claimed.

## Data sources

- [GDC TCGA-LUAD](https://portal.gdc.cancer.gov/projects/TCGA-LUAD)
- [GDC TCGA-LUSC](https://portal.gdc.cancer.gov/projects/TCGA-LUSC)
- [NCI Imaging Data Commons](https://portal.imaging.datacommons.cancer.gov/)
- [The Cancer Imaging Archive](https://www.cancerimagingarchive.net/)
- I3LUNG — separate released research data and model outputs; see the [research handover](docs/vht/README.md) for local requirements.

Use the saved source identities, checksums, discovery plans and imaging inventory to describe the exact experimental inputs.
