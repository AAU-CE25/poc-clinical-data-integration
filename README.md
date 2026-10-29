# Lung cancer research lakehouse PoC (TCGA-LUAD / TCGA-LUSC)

This repository focuses on batch ingestion and harmonization for a pan-cancer research lakehouse, starting with open-access TCGA-LUAD and TCGA-LUSC data from the [NCI GDC](https://api.gdc.cancer.gov). Planned outputs are a consolidated **patient snapshot / dashboard bundle with image and selected shape-asset references** and **survival-analysis research data**; this PoC does not claim clinical validity. The proposed infrastructure links and versions existing patient-specific segmentation/model assets for downstream 3D visualization. Generating segmentations, mesh conversion algorithms, dashboard/timeline UI, rendering and dynamic time-aligned anatomy remain downstream, not implemented here. References do not imply local pixels, verified meshes or guaranteed previews/downloads.

Status: pinned GDC manifest/raw landing and CT metadata references, plus an **optional local Python/Delta metadata pilot for TCGA-50-5045** described below. The [revised logical models](docs/data-models/data-model-imaging.md) remain proposals for final all-domain review; the pilot implements only bounded projections. Full harmonization, orchestration and production products remain future work; no cloud platform is selected.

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

`gdc-sample-data` validates the committed cohort, GDC manifest, and CT references, displays the total selected bytes before downloading, and verifies every selected file's size and MD5 afterward. There is no default size cap; optionally pass `--budget-mb N` to set your own limit. The current snapshot is 44.48 MB. Reruns skip valid files and replace missing/corrupt files. It never refreshes or reselects the cohort. **`data/` is intentionally untracked:** each device must download its own copy. These instructions require this tooling and the canonical metadata to be present in the checkout; uncommitted local changes are not available through a fresh clone.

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

## Local Python + Delta pilot

This approved first slice is **only TCGA-50-5045**, using its pinned, locally landed BCR XML and the separately supplied metadata ZIP. It does not expand the cohort, import the colleague's absent clinical tables, download CT/PET/SEG/STL, generate meshes, render a dashboard, fit models or create survival labels. Imaging paths/hashes remain declarations, not verified binary assets.

Install the optional extra in the existing repository virtual environment; the normal GDC commands do not require Delta. From the repository root in Windows PowerShell:

```powershell
.\.venv\Scripts\python -m pip install -e ".[prototype]"
$metadataZip = "C:\path\to\VHT_Data_Metadata_Export_9252.zip" # Supply the actual local path
.\.venv\Scripts\lakehouse-pilot --metadata-zip $metadataZip `
  --metadata-sha256 54cfed7a490efc0cc40410a9ad3b055a787b81d9a64c26ad21bc482f0234a634 `
  --output .\data\lakehouse_pilot
```

The SHA256 above identifies the inspected metadata export, **not SEG/STL bytes**. `--metadata-sha256` is optional for another explicitly chosen export; every run records the actual archive hash. The fixed pilot cannot be changed through a participant flag. `--cohort`, `--manifest`, `--imaging-manifest` and `--raw-root` support local input-path overrides, not source refresh. Missing/corrupt clinical XML fails with the existing `gdc-sample-data` setup/repair instructions; the pilot never downloads anything.

| Output under `data\lakehouse_pilot` | Physical prototype projection / selected rows per real-input bundle |
|---|---|
| `bronze\<sha256>\<name>`; `bronze\receipts.jsonl` | Immutable copies of metadata ZIP, clinical XML, cohort and both manifests; SHA256/bytes, source IDs/releases, execution versions and operational receipts. |
| `silver\participants`; `silver\clinical_facts` | 1 participant; 4 unreconciled clinical records: initial diagnosis context, patient outcome, one source follow-up and one radiation treatment. |
| `silver\studies`; `silver\series` | 1 study; 4 series (3 existing CT references and the SEG's own series). |
| `silver\annotations`; `silver\segments` | 1 annotation revision; 2 segments (lung and FDG-avid tumour, no nodule). |
| `silver\source_references` | 1 unresolved exact source-series reference, not replaced by another CT series; modality and instance/frame references remain unknown. |
| `silver\model_assets`; `silver\asset_inputs` | 2 declared STL assets; 2 links to exact segment revisions. Binaries absent, integrity `not_checked`. |
| `gold\patient_bundles` | One Delta record per distinct publication, containing bundle JSON and exact Silver row/table-version pins; not an unversioned JSON/CSV substitute for Silver. |

`prototype.schemas()` defines explicit Arrow/Delta schemas: strings, int64 clinical offsets/segment numbers, float64 geometry, typed lists for grids/spacing/origin and a nested 3 x 3 matrix. Optional/all-null fields remain explicitly typed. `source_values_json` preserves namespace-qualified XML tags, source text, attributes (including precision/procurement/nil) and missingness reasons. Only a documented clinical subset is projected; original XML remains in Bronze. The real input preserves pathologic-stage null / `Discrepancy`, clinical-stage null / `Not Applicable`, edition `6th`, age `57` as reported, and death offset `2174` as a raw observation, not a reconciled label.

Development verification retains successive code-fingerprint publications, so physical table totals can exceed the selected per-bundle counts above. These are execution/provenance revisions, not extra patients/scans; unchanged reruns add no rows or commits. The [report notes](PROJECT_CONSIDERATIONS.md#package-separation-decision-and-compatibility-2026-10-29) record the current publication history and measured counts.

The CLI prints a `bundle_id`. Read that explicit publication and its pinned Delta revision, not an arbitrary latest clinical row:

```python
from pathlib import Path
from deltalake import DeltaTable
from lakehouse_poc.lakehouse.prototype import read_bundle

root = Path(r"data\lakehouse_pilot")
bundle = read_bundle(root, "paste the bundle_id printed by the CLI")
pin = bundle["silver"]["clinical_facts"]
table = DeltaTable(str(root / "silver" / "clinical_facts"),
                   version=pin["table_version"]).to_pyarrow_table()
clinical = [row for row in table.to_pylist() if row["row_id"] in pin["row_ids"]]
print(clinical)
print(bundle["clinical_alignment"])  # unknown_unaligned
```

Stable `fact_id` values are source-scoped; `row_id` identifies an immutable revision and supplies annotation/segment/asset version FKs. Revisions include source hashes, mapping/pipeline/code and dependency versions, never operational timestamps. This first projection ties imaging revisions to the whole ZIP hash: repacking/changing the ZIP can create provenance revisions, **not new scans**. Unchanged reruns append receipts but no facts, table commits or Gold bundles; changed inputs preserve prior revisions/publications. Table schema changes require explicit review rather than automatic migration/overwrite.

The code fingerprint reads the actual lakehouse and extractor-helper module source locations, independently of the working directory. Reorganizing or changing those sources can append an execution revision without changing stable fact identities or old bundles.

Publication validates the complete metadata graph and typed pilot projection, appends Silver revisions, reads back the pinned graph, then commits Gold last. There is no cross-table transaction: failed runs can leave unpublished Silver rows and a `failed` receipt, while prior Gold bundles remain pinned and readable. Do not `VACUUM`/remove retained data or logs needed by these bundles. This small prototype scans local tables for idempotency; it is not a scalable merge service.

Only one writer per output root is supported, guarded by `.writer.lock`. A crash can leave a stale lock: inspect its PID and confirm the writer is stopped before manually removing that specific lock. Keep custom output roots ignored/untracked. Unknown source-series resolution, null scan-to-clinical alignment, absent binaries and unverified geometry/conversion are allowed, visible metadata states; contradictions, duplicate/orphan links, checksum errors and invalid geometry block publication. No disease-state interpolation or preferred AI/radiologist variant is inferred.

## Repository map

This is **one Python distribution** with separate source responsibilities and matching test folders:

```text
src\lakehouse_poc\
    __init__.py
    extractors\
        __init__.py
        barcode.py
        cohort.py
        manifest.py
        landing.py
        sample_data.py
    lakehouse\
        __init__.py
        pilot_inputs.py
        prototype.py
tests\
    extractors\
        test_pipeline.py
        test_sample_data.py
    lakehouse\
        test_prototype.py
```

`extractors` selects, downloads and verifies source data (`gdc-*` commands); it does not require Delta. `lakehouse` validates supplied source inputs, writes Delta Silver revisions and publishes Gold bundles (`lakehouse-pilot`). It reuses read-only extractor validation/path helpers rather than duplicating ingestion logic. Python imports use these subpackages; command names and default `data\raw\gdc` / `data\lakehouse_pilot` locations are unchanged.

After updating an existing checkout to this layout, regenerate its installed command launchers with `.\.venv\Scripts\python -m pip install -e . --no-deps`. This changes entry-point module paths, not application dependencies or stored data.

| Path | Purpose |
|---|---|
| `cohorts/tcga_lung_multimodal.tsv` | Canonical participant IDs, GDC UUIDs, selection provenance |
| `manifests/tcga_lung_multimodal_open.tsv` | Pinned GDC file IDs, sizes, MD5s and lineage |
| `manifests/tcia_tcga_lung_ct_references.tsv` | CT patient/study/series references; no pixels |
| `src/lakehouse_poc/extractors/` | Source selection, manifests, download/verification and barcode helpers; no optional Delta imports |
| `src/lakehouse_poc/lakehouse/` | Offline pilot: input validation, explicit schemas, immutable Delta revisions and controlled publication |
| `tests/extractors/`, `tests/lakehouse/` | Mirrored offline tests for extraction and lakehouse persistence respectively |
| `docs/` | Architecture, data sources, simulation and harmonization |
| `data/` | Ignored local downloads and receipts; never commit |

## Troubleshooting

| Problem | Action |
|---|---|
| Metadata file not found | Change to the repository root, or pass explicit metadata paths. |
| Python is older than 3.11 | Install Python 3.11+ and recreate `.venv`; check `python --version` (`python3` on Linux/macOS). |
| Optional budget exceeded | No download starts if your explicit `--budget-mb N` limit is exceeded. Select fewer types, increase your limit after inspecting the manifest, or omit the flag for no cap. Both download CLIs require a positive finite limit when supplied. |
| Missing file or checksum mismatch | Rerun without `--verify-only` to repair. Repeated checksum failures require investigation, not accepting modified data. |
| Proxy, timeout or HTTP error | Check connectivity/proxy policy for `https://api.gdc.cancer.gov`; requests honors `HTTPS_PROXY` and `REQUESTS_CA_BUNDLE`. Do not disable TLS verification. Rerun after fixing access. |
| Git authentication error | Clone access is separate; public GDC downloads do not use Git credentials or require GDC authentication. |

## Maintainers: explicit metadata refresh and development

Do **not** run selection/manifest generation for routine setup. These advanced commands query live APIs and may change cohort membership, file IDs, release metadata, and sizes. Review/version any resulting metadata together before distributing it. Raw data remains ignored.

```powershell
.\.venv\Scripts\python -m pip install -e ".[dev]"
.\.venv\Scripts\pytest
.\.venv\Scripts\python -m pytest tests\extractors
# Prototype persistence tests require the optional extra:
.\.venv\Scripts\python -m pip install -e ".[prototype,dev]"
.\.venv\Scripts\python -m pytest tests\lakehouse
# Explicitly refresh cohort selection and CT reference metadata:
.\.venv\Scripts\gdc-cohort
# Explicitly regenerate the GDC manifest for that cohort:
.\.venv\Scripts\gdc-manifest --cohort cohorts\tcga_lung_multimodal.tsv
# Low-level landing (normally use gdc-sample-data instead):
.\.venv\Scripts\gdc-land
```

Linux/macOS uses `.venv/bin/` in place of `.\.venv\Scripts\`. The optional first-N research selector requires an explicit output (`gdc-manifest -n 5 --output <separate.tsv>`); it is not the canonical sample. Selection criteria and source limitations are in [data sources](docs/data-sources.md).

## Docs

- [High-level architecture diagram](docs/diagrams/architecture.md)
- Data models: [Clinical](docs/data-models/data-model-clinical.md), [Biospecimen](docs/data-models/data-model-biospecimen.md), [Molecular](docs/data-models/data-model-molecular.md), [Imaging](docs/data-models/data-model-imaging.md)
- [Project overview, architecture, data model, roadmap](docs/overview.md)
- [Data sources, imaging, and TCGA barcodes](docs/data-sources.md)
- [Simulated clinics and harmonization](docs/simulation-and-harmonization.md)
- [Project considerations, inspected handoff evidence and report sources](PROJECT_CONSIDERATIONS.md)
