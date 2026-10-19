# Lung cancer research lakehouse PoC (TCGA-LUAD / TCGA-LUSC)

This repository focuses on batch ingestion and harmonization for a pan-cancer research lakehouse, starting with open-access TCGA-LUAD and TCGA-LUSC data from the [NCI GDC](https://api.gdc.cancer.gov). Downstream consumers are a multimodal patient representation for 2D/3D cancer visualization and ML research (for example survival, risk, outcomes, subtype, or response exploration); this PoC does not claim clinical validity. TCGA/TCIA can support a research representation, not a full digital twin, which would require longitudinal updates and simulation.

Status: phase 1 foundation — GDC manifest + raw landing only. Spark/Delta transforms, imaging integration, and orchestration are future work.

## Quickstart: obtain the sample

Requires **Python 3.11+** and internet access to public GDC endpoints. Run from the cloned repository root. No activation or imaging account is needed.

**Windows PowerShell**

```powershell
git clone https://github.com/AAU-CE25/poc-clinical-data-integration.git
Set-Location poc-clinical-data-integration
py -3.11 -m venv .venv
.\.venv\Scripts\python -m pip install -e .
.\.venv\Scripts\gdc-sample-data
```

**Linux/macOS**

```sh
git clone https://github.com/AAU-CE25/poc-clinical-data-integration.git
cd poc-clinical-data-integration
python3 -m venv .venv
.venv/bin/python -m pip install -e .
.venv/bin/gdc-sample-data
```

`gdc-sample-data` validates the committed cohort, GDC manifest, and CT references, checks the **50 MB** budget before downloading, and verifies every selected file's size and MD5 afterward. Reruns skip valid files and replace missing/corrupt files. It never refreshes or reselects the cohort. **`data/` is intentionally untracked:** each device must download its own copy. These instructions require this tooling and the canonical metadata to be present in the checkout; uncommitted local changes are not available through a fresh clone.

## What you get

These counts describe the committed metadata snapshot, not fixed API promises; the command validates metadata relationships and reports counts from the selected manifest.

| Artifact | Current snapshot |
|---|---|
| Cohort | 10 observed participants: 5 TCGA-LUAD + 5 TCGA-LUSC |
| GDC files | 40 files; 44,479,254 bytes (44.48 MB) |
| Data types | Clinical BCR XML, biospecimen BCR XML, STAR counts TSV, masked mutation MAF; 5 files/type/project |
| Imaging references | 65 CT series across 20 studies; metadata/UID references only |
| DICOM pixels | **Not downloaded** |

Files land unchanged under `data/raw/gdc/`; receipts append to `data/raw/gdc/_receipts/tcga_lung_multimodal.jsonl`. Verify offline with `gdc-sample-data --verify-only`. To obtain only a subset, use a repeatable flag such as `--data-type "Clinical Supplement"`; final validation then covers only the selected types. Other overrides: `--budget-mb`, `--cohort`, `--manifest`, `--imaging-manifest`, `--root`, and `--receipt` (see `--help`).

## Repository map

| Path | Purpose |
|---|---|
| `cohorts/tcga_lung_multimodal.tsv` | Canonical participant IDs, GDC UUIDs, selection provenance |
| `manifests/tcga_lung_multimodal_open.tsv` | Pinned GDC file IDs, sizes, MD5s and lineage |
| `manifests/tcia_tcga_lung_ct_references.tsv` | CT patient/study/series references; no pixels |
| `src/lakehouse_poc/` | Python CLIs, cohort selection, manifest and landing helpers |
| `tests/` | Offline tests with mocked downloads |
| `docs/` | Architecture, data sources, simulation and harmonization |
| `data/` | Ignored local downloads and receipts; never commit |

## Troubleshooting

| Problem | Action |
|---|---|
| Metadata file not found | Change to the repository root, or pass explicit metadata paths. |
| Python is older than 3.11 | Install Python 3.11+ and recreate `.venv`; check `python --version` (`python3` on Linux/macOS). |
| Budget exceeded | No download starts. Select fewer types or inspect the manifest before explicitly changing `--budget-mb`; the default stays 50 MB. |
| Missing file or checksum mismatch | Rerun without `--verify-only` to repair. Repeated checksum failures require investigation, not accepting modified data. |
| Proxy, timeout or HTTP error | Check connectivity/proxy policy for `https://api.gdc.cancer.gov`; requests honors `HTTPS_PROXY` and `REQUESTS_CA_BUNDLE`. Do not disable TLS verification. Rerun after fixing access. |
| Git authentication error | Clone access is separate; public GDC downloads do not use Git credentials or require GDC authentication. |

## Maintainers: explicit metadata refresh and development

Do **not** run selection/manifest generation for routine setup. These advanced commands query live APIs and may change cohort membership, file IDs, release metadata, and sizes. Review/version any resulting metadata together before distributing it. Raw data remains ignored.

```powershell
.\.venv\Scripts\python -m pip install -e ".[dev]"
.\.venv\Scripts\pytest
# Explicitly refresh cohort selection and CT reference metadata:
.\.venv\Scripts\gdc-cohort
# Explicitly regenerate the GDC manifest for that cohort:
.\.venv\Scripts\gdc-manifest --cohort cohorts\tcga_lung_multimodal.tsv
# Low-level landing (normally use gdc-sample-data instead):
.\.venv\Scripts\gdc-land
```

Linux/macOS uses `.venv/bin/` in place of `.\.venv\Scripts\`. The optional first-N research selector requires an explicit output (`gdc-manifest -n 5 --output <separate.tsv>`); it is not the canonical sample. Selection criteria and source limitations are in [data sources](docs/data-sources.md).

## Docs

- [Project overview, architecture, data model, roadmap](docs/overview.md)
- [Data sources, imaging, and TCGA barcodes](docs/data-sources.md)
- [Simulated clinics and harmonization](docs/simulation-and-harmonization.md)
