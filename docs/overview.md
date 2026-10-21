# Overview

## Goal and scope
This repository builds the batch lakehouse and data harmonization foundation for pan-cancer research, starting with TCGA-LUAD (585 GDC cases) and TCGA-LUSC (504; counts verified in Oct 2026). TCGA and TCIA are curated archives, not operational multi-site clinic feeds, so simulated clinic centers remain necessary to exercise source integration.

The two planned outputs are (1) a consolidated **patient snapshot with image references** and (2) **survival-analysis research data** across participants. The snapshot includes available diagnosis/stage/demographics, selected molecular summaries, missingness and provenance; it is an assembled data product, not necessarily a single-timepoint observation or an actual patient image. Retain known dates/offsets per observation without inventing chronology. A simple snapshot display may be a downstream demonstration, not a lakehouse implementation requirement.

Clinical timeline UI, scan/volume rendering, 3D reconstruction, segmentation, patient-specific anatomy and dynamic digital twins are out of scope. Neither pixel downloads nor masks are required for the snapshot/reference output. These are research prototypes, not clinically validated products; controlled-access data is also out of scope.

## Architecture and stack rationale
- **Lake** (OneLake/object storage): keeps immutable native files and accommodates structured, semi-structured, binary scientific/imaging, and unstructured data.
- **Warehouse / relational database**: viable for small structured datasets, including molecular tables; native source files still need file/object storage.
- **Lakehouse (Delta)**: Delta tables over lake storage provide schema, versioning/time travel, and SQL for structured data. Not every artifact belongs in Delta: retain native DICOM, SVS, PDF, BAM, and raw source files in object storage; put extracted metadata, mappings, clinical/molecular tables, lineage, quality results, and derived features in Delta. Delta is not Postgres: no enforced foreign keys and atomicity is per table, so quality checks and controlled publication are required. See [Fabric medallion architecture](https://learn.microsoft.com/fabric/onelake/onelake-medallion-lakehouse-architecture).
- **Batch ingestion**: GDC releases and clinic exports arrive as files; streaming adds nothing.
- Proposed stack: PySpark/Python + SQL transforms; orchestrator = Fabric Data Factory pipelines (or Dagster without Fabric); consumption via Power BI / SQL / Python.

## Architecture at a glance

The [batch architecture diagram](diagrams/architecture.md) shows seed data, simulated centers, harmonization and the snapshot/reference and survival-data outputs. Separate conceptual data models cover [clinical](data-models/data-model-clinical.md), [biospecimen](data-models/data-model-biospecimen.md), [molecular](data-models/data-model-molecular.md) and [imaging](data-models/data-model-imaging.md) records, with source mappings and quality rules; none is an implemented schema.

## Lakehouse layers
The chosen medallion design has **three logical layers**, not separate services or a commitment to separate physical lakehouses, a cloud platform or deployment.

1. **Bronze / raw landing** — immutable as-received native files, simulated centre exports and CT reference metadata, with manifests, checksums, licenses/access class and source/batch IDs (`data/raw/gdc/<project>/<data_type>/<file_id>/<file_name>`, receipts).
2. **Silver / harmonized** — shared patient-linked clinical, biospecimen, molecular and imaging-reference Delta tables. Parse source formats, resolve local-to-canonical identity links, map codes/units and validate while building Silver; parsing/staging is a processing step, not a required fourth persisted layer. Preserve source IDs, missingness and temporal context, including GDC `days_to_*` offsets.
3. **Gold / published products** — versioned patient-snapshot tables with linked image references (optional JSON snapshot export) and a separate survival-analysis dataset with defined time origin, duration, event and censoring semantics. Products need not be aggregates or flatten every patient detail into one row. A downstream display consumes these products rather than raw files; source/API references are not guaranteed viewer URLs, previews or downloads.

Source archives remain unchanged. Native DICOM/SVS/PDF/BAM files, if later needed, stay in file/object storage; Delta holds structured records, not binary payloads. The current snapshot/reference scope requires no pixel ingestion. Delta commits are per table; publication must identify compatible input versions rather than assume cross-table atomicity. See the [diagram and design tradeoffs](diagrams/architecture.md).

## Initial canonical model (sketch)
Model participant -> specimen/sample -> aliquot -> assay, and link clinical events and imaging studies/series/instances without flattening away their relationships. Core entities are listed in the Silver layer above. Every event should retain a time origin and source temporal values, including GDC `days_to_*` offsets. Lineage includes `source_system`, `source_file_id`, `batch_id`, `is_synthetic`, `mapping_version`, and `ingested_at`; preserve observed values separately from synthetic or derived values.

## Standards and interfaces
- [FHIR](https://hl7.org/fhir/) + [mCODE](https://mcodeinitiative.org/) for oncology clinical exchange.
- [DICOM](https://www.dicomstandard.org/) identifiers describe imaging references; DICOMweb pixel access and DICOM SEG segmentation are possible future extensions outside this PoC.
- [OMOP CDM](https://ohdsi.github.io/CommonDataModel/) is an optional analytics projection, not necessarily the primary multimodal canonical model.
- [GA4GH Phenopackets](https://phenopacket-schema.readthedocs.io/) may be useful as a research exchange package joining phenotype and genomics.

## Downstream ML requirements and limits
Survival analysis needs a duration, event/censoring indicator, explicit time origin, and right-censoring treatment; it is not ordinary binary classification. Split by participant (never sample/aliquot), keep related records in one split, and fit preprocessing on training data only. Record dataset version, feature provenance, mappings, inclusion/exclusion criteria, missingness, label definition, and GDC release. TCGA has sparse/obfuscated timelines and incomplete treatment/follow-up, limiting causal and clinical conclusions; external validation is required. Site-held-out evaluation is useful only when site assignments are meaningful; synthetic-site performance does not establish real clinical generalization.

## Open questions for the snapshot / ML team
- Which survival time origin and event definition are scientifically appropriate, and what follow-up threshold is acceptable?
- Which available diagnosis, stage, demographic and molecular fields are most useful in a simple patient snapshot?
- Which variables are mandatory, what missingness is tolerable, and what external validation cohort is feasible?
- What versioning/reproducibility and refresh cadence are needed as GDC/TCIA collections change?
- Which exchange/output formats and vocabularies are preferred?

## Roadmap
1. **Phase 1 foundation**: reproducible GDC manifests and checksum-verified raw landing — implemented; the matched multimodal cohort is the canonical sample.
2. **Matched multimodal cohort**: select five LUAD and five LUSC participants present in TCIA CT metadata and GDC with open clinical, biospecimen, STAR counts, and masked mutation. The current definition and GDC manifests are in `cohorts/tcga_lung_multimodal.tsv` and `manifests/tcga_lung_multimodal_open.tsv`. GDC files are landed; TCIA DICOM is referenced only, not downloaded.
3. **Next snapshot milestone**: join participant -> specimen -> assay and existing imaging reference metadata; publish consolidated patient snapshots with missingness/provenance and a linked reference list. Do not download pixels or generate masks for this milestone.
4. **Parallel/next ML milestone**: define the survival task/label; build a participant-level analysis dataset, baseline survival model, and reproducibility/leakage checks. Model implementation remains downstream of this repository's current scope.
5. **Later**: introduce simulated clinics with controlled differences first, then intentional errors; build Delta layers/orchestration and quality gates; publish versioned products.
