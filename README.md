# Lung cancer research lakehouse PoC (TCGA-LUAD / TCGA-LUSC)

Proof of concept for a lakehouse that harmonizes pan-cancer data from simulated clinic centers and serves versioned datasets to ML / a digital human twin. Starting data: open-access TCGA lung cohorts from the [NCI GDC](https://api.gdc.cancer.gov). Ingestion is **batch**.

Status: phase 1 — GDC manifest + raw landing only (no Spark/Delta/orchestration yet).

## Run

Requires Python 3.11+.

```powershell
python -m venv .venv
.\.venv\Scripts\pip install -e ".[dev]"      # Linux/macOS: .venv/bin/pip
.\.venv\Scripts\gdc-manifest -n 5            # writes manifests/tcga_lung_open.tsv (first N cases/project)
.\.venv\Scripts\gdc-land                     # downloads to data/raw/gdc/ (gitignored), md5-verified
.\.venv\Scripts\pytest                       # offline unit tests
```

`gdc-land` aborts before downloading if the manifest exceeds `--budget-mb` (default 50); use `--data-type` (repeatable) to filter. Reruns skip files already present with matching md5 and append to `data/raw/gdc/_receipts/landing.jsonl`.
The default cohort (N=5 per project, 39 files) is ~46 MB, ~42 MB of it STAR expression TSVs.

## Docs

- [Project overview, architecture, data model, roadmap](docs/overview.md)
- [Data sources and TCGA barcodes](docs/data-sources.md)
- [Simulated clinics and harmonization](docs/simulation-and-harmonization.md)
