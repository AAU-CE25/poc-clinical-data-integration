# Overview

## Goal and scope
Build a lakehouse for pan-cancer data, starting with TCGA-LUAD (585 cases) and TCGA-LUSC (504) from the GDC (counts as of Oct 2026). Several clinic centers are simulated as data producers (no real multi-site feeds exist), data is harmonized into a canonical model, and versioned datasets are served to ML and a digital human twin. Controlled-access data is out of scope.

## Architecture and stack rationale
- **Lake** (OneLake/object storage): cheap, schema-on-read, keeps raw files (XML, MAF, TSV, images) exactly as received.
- **Warehouse**: enforced schemas/constraints, but poor for raw files and large assay data.
- **Lakehouse (Delta)**: Delta tables over lake storage give schema, versioning/time travel and SQL for structured data. Delta is not Postgres: no enforced foreign keys and atomicity is per table, so quality checks and controlled publication are required.
- **Batch ingestion**: GDC releases and clinic exports arrive as files; streaming adds nothing.
- Proposed stack: PySpark/Python + SQL transforms; orchestrator = Fabric Data Factory pipelines (or Dagster without Fabric); consumption via Power BI / SQL / Python.

## Layers
1. **Raw landing** — immutable, exactly as downloaded, with provenance (`data/raw/gdc/<project>/<data_type>/<file_id>/<file_name>`, receipts).
2. **Source-normalized** — tables parsed per source, original IDs kept.
3. **Harmonized canonical** — one model, driven by mapping tables.
4. **Versioned research/ML datasets** — published snapshots; split by participant.

## Initial canonical model (sketch)
Model participant -> specimen/sample -> aliquot -> assay, not a flat patient table.
- `participant`: participant_id, source ids, sex, birth/vital info
- `specimen`: specimen_id, participant_id, sample type, aliquot ids, site
- `diagnosis`: participant_id, ICD-O-3 morphology/topography, ICD-10, stage, age at diagnosis
- `exposure`: participant_id, smoking status, pack-years, etc.
- `outcome`: participant_id, vital status, days to death / last follow-up
- Lineage fields on every table: `source_system`, `source_file_id`, `batch_id`, `is_synthetic`, `mapping_version`, `ingested_at`.

## Open questions for the ML / digital-twin team
- Target tasks and labels (survival, subtype, mutation prediction)? Required modalities per patient?
- Which variables are mandatory in the canonical model, and what missingness is tolerable?
- Dataset versioning/reproducibility needs; refresh cadence when GDC releases change.
- Is the twin fed per-participant snapshots or longitudinal histories?
- Preferred vocabularies (OMOP vs GDC dictionary) and output formats.

## Roadmap
1. **Phase 1**: clinical + biospecimen for a small cohort (manifest, landing, parsing) — manifest/landing done.
2. **Phase 2**: mutation (MAF) and RNA expression, linked via file->case/aliquot metadata.
3. **Phase 3**: simulated clinics (documented differences first, injected errors later).
4. **Phase 4**: Delta tables and orchestration; quality checks and controlled publication.
