# Overview

## Goal and scope
This repository builds the batch lakehouse and data harmonization foundation for pan-cancer research, starting with TCGA-LUAD (585 GDC cases) and TCGA-LUSC (504; counts verified in Oct 2026). TCGA and TCIA are curated archives, not operational multi-site clinic feeds, so simulated clinic centers remain necessary to exercise source integration.

The two planned outputs are (1) a consolidated **patient snapshot / dashboard bundle with image and selected shape-asset references** and (2) **survival-analysis research data** across participants. The snapshot includes available diagnosis/stage/demographics, selected molecular summaries, missingness and provenance. Infrastructure should link and version existing patient-specific DICOM SEG and derived STL/model assets for downstream 3D visualization. An assembled bundle is not necessarily a single-timepoint patient state.

Segmentation generation, reconstruction/conversion algorithms, dashboard/timeline UI, scan/3D rendering and dynamic time-aligned anatomy remain downstream, not implemented deliverables here. Reference-only imaging is valid; downloading every CT/PET volume is not required to design metadata or link an existing mesh. These are research prototypes, not clinically validated products; controlled-access data is out of scope. The revised logical models are **proposals for final all-domain review**; the separately approved local pilot implements only the projections below, not the full lakehouse.

## Architecture and stack rationale
- **Lake** (file/object storage; OneLake is one option): keeps immutable native files and accommodates structured, semi-structured, binary scientific/imaging, and unstructured data.
- **Warehouse / relational database**: viable for small structured datasets, including molecular tables; native source files still need file/object storage.
- **Lakehouse (Delta proposed)**: Delta tables over lake storage provide schema, versioning/time travel, and SQL for structured data. Retain native DICOM/SEG, masks, STL/model assets, SVS, PDF, BAM and raw source files in object storage; put extracted metadata, relationships, mappings, clinical/molecular tables, lineage, quality results and derived features in tables. Delta is not Postgres: no enforced foreign keys and atomicity is per table, so quality checks and controlled publication are required. See [Fabric medallion architecture](https://learn.microsoft.com/fabric/onelake/onelake-medallion-lakehouse-architecture).
- **Batch ingestion**: GDC releases and clinic exports arrive as files; streaming adds nothing.
- Current local pilot: Python + `deltalake`/PyArrow, no Spark or cloud. Later stack candidates remain PySpark/Python + SQL transforms and Fabric Data Factory (or Dagster without Fabric), with Power BI / SQL / Python consumption; these are not deployed choices.

## Architecture at a glance

The [batch architecture diagram](diagrams/architecture.md) shows seed data, simulated centers, existing-asset metadata and the snapshot/bundle and survival-data outputs. Separate conceptual models cover [clinical](data-models/data-model-clinical.md), [biospecimen](data-models/data-model-biospecimen.md), [molecular](data-models/data-model-molecular.md) and [imaging](data-models/data-model-imaging.md) records, with source mappings and quality rules. They are not complete implemented schemas; the limited local projections are specified below.

## Lakehouse layers
The chosen medallion design has **three logical layers**, not separate services or a commitment to separate physical lakehouses, a cloud platform or deployment.

1. **Bronze / raw landing** — immutable as-received files, simulated centre exports and source/asset manifests, with checksums, licenses/access class and source/batch IDs (`data/raw/gdc/<project>/<data_type>/<file_id>/<file_name>`, receipts). Record whether assets are merely declared, landed or verified; the colleague export is metadata only.
2. **Silver / harmonized** — shared patient-linked clinical, biospecimen, molecular and imaging records, with annotation/content revisions, segments, source-image links and derived-asset provenance; Delta is proposed. Parsing, identity resolution, code/unit mapping and validation are processing steps, not a required fourth persisted layer. Preserve missingness and source temporal context.
3. **Gold / published products** — versioned patient-snapshot/dashboard bundles (optional JSON export) and a separate survival-analysis dataset. Bundles pin clinical, annotation/segment/mesh, mapping and derivation revisions with selection, alignment and missingness rules. Survival origin/event/censoring policy must be agreed before publication. Products need not flatten patient details into one row; source/API links are not guaranteed previews/downloads.

Source archives remain unchanged; native and derived binary payloads stay in file/object storage, not Delta rows. Delta commits are per table; publication must identify compatible input versions rather than assume cross-table atomicity. See the [diagram and design tradeoffs](diagrams/architecture.md).

## Shared identity, time, revision and provenance contract

This logical contract applies to all four domain sketches; common fields are omitted from diagrams for readability. It does not select an all-domain SCD2, event-sourcing or fully bitemporal implementation.

| Concern | Proposed contract |
|---|---|
| Shared identity | One canonical `participant_id` across domains; retain `(source_system / collection namespace, local_patient_id) -> participant_id` evidence and mapping version, including TCGA barcode/GDC case UUID. A cohort groups participants; it is not a patient identity. Keep participant -> sample -> portion -> analyte -> aliquot -> assay-input roles intact. Patient linkage alone does not associate an assay, treatment or nodule with a particular diagnosis. |
| Clinical/event time | Preserve a source date **or** offset with its origin, precision, units and de-identification/alignment status when available (for example GDC `days_to_*`). Unknown time stays null, never ingestion time or a manufactured calendar date. Handoff `index_date` is a label, not a date; all 36 scan `clinical_day` values are null. |
| Knowledge and processing time | Keep source-created/source-updated times, `ingested_at` and record-revision time separate. Record segmentation/mesh `derived_at` and creator/algorithm version when known; deriving a new mesh from an old scan is not a new scan or clinical observation. Missing timestamps remain unknown. |
| Fact versus revision | Diagram IDs denote stable fact/object identity unless explicitly named as version IDs. Retained interpretations also have immutable `record_version_id` values (historical identity: fact ID + revision ID). Re-ingesting unchanged source/content with the same mapping is idempotent, not a new observation. Preserve corrections under the same evidenced fact identity; a distinct clinical observation has its own identity. Uncertain correspondence stays separate/unresolved, never inferred from patient/day or file order. |
| Source versus content identity | Keep source namespace, record/file ID, archive release, authoritative object-version UUID where supplied, checksum algorithm/value and canonical content revision separately. DICOM UIDs can stay unchanged when IDC bytes change. Unknown source release/UUID is null; UUID-looking filenames are not proof. Declared hashes and paths do not establish landed/verified bytes. |
| Derivation and alternatives | Pin parent/input content and record revisions for derived assets/products. Preserve competing AI/radiologist annotations and known creator/correction evidence; selection/adjudication records status, rationale and responsible process/version. Do not assume a linear supersession chain, newest/best variant or longitudinal lesion correspondence. |
| Provenance | Retain `source_system`, source namespace/record/file, `batch_id`, `mapping_version`, pipeline/code version, known creation/ingestion metadata and `origin` (observed/derived/synthetic). Preserve mixed origins, such as observed biology in a synthetic clinic wrapper, rather than one misleading flag. Missing source/code evidence remains explicit. |
| Publication and retention | Gold pins compatible observation, annotation/segment/asset, identity-mapping and derivation revisions with alignment, missingness and selection rules. Logical PK/FK and content/geometry checks are publication gates, not enforced Delta constraints. Per-table commits are not a cross-table transaction; [Delta time travel/VACUUM](https://docs.delta.io/delta-utility/) retention is not durable domain history. |

The [imaging model](data-models/data-model-imaging.md) specifies source-series/instance links and geometry. Static patient-linked shapes with unknown clinical alignment are valid metadata; they are not validated time-aligned anatomy. The colleague's clinical checkpoint is a distinct source/derivation, not a replacement for pinned BCR XML. Evidence and remaining provenance gaps are in the [report notes](../PROJECT_CONSIDERATIONS.md#colleague-metadata-handoff-reviewed-2026-10-29).

## Implemented local pilot projection

The approved Python + `deltalake`/PyArrow prototype is offline and single-writer, with no Spark/cloud. It fixes the participant to TCGA-50-5045, checks its pinned Clinical Supplement size/MD5, validates all imaging export relationships, and publishes **only that participant**. Bronze copies the ZIP/XML/source manifests with checksummed receipts. Nine append-only Silver Delta tables project participant/clinical facts, study/series, annotation revisions, segments, source references, declared model assets and exact input links; a tenth Delta table publishes Gold bundles last, pinning row IDs, table versions, source hashes and execution versions.

This is not one physical table per logical box: `annotations` embeds stable annotation identity plus content revision; `clinical_facts` projects a small source-linked subset rather than all clinical tables. Explicit schemas keep nulls typed and geometry in typed lists; source attributes/missingness remain in JSON alongside structured values. No source-to-clinical alignment, binary verification or preferred correction is invented. Idempotent reruns preserve facts/commits; changed inputs append revisions, and failures cannot make a partial Silver graph look published. Previous bundles require retained Delta data/logs; there is no cross-table transaction or production concurrency claim.

See the [run/read commands and physical table inventory](../README.md#local-python--delta-pilot). Full model agreement, broader harmonization/simulation and orchestration remain pending; this local approval does not authorize cohort expansion, molecular transforms, a dashboard or predictions.

## Standards and interfaces
- [FHIR](https://hl7.org/fhir/) + [mCODE](https://mcodeinitiative.org/) for oncology clinical exchange.
- [DICOM](https://www.dicomstandard.org/) identifiers and SEG metadata support exact source/annotation/segment relationships; linking/versioning existing assets is in the proposed infrastructure scope. Pixel access, segmentation algorithms and rendering are not implemented.
- [OMOP CDM](https://ohdsi.github.io/CommonDataModel/) is an optional analytics projection, not necessarily the primary multimodal canonical model.
- [GA4GH Phenopackets](https://phenopacket-schema.readthedocs.io/) may be useful as a research exchange package joining phenotype and genomics.

## Downstream ML requirements and limits
Survival analysis needs a duration, event/censoring indicator, explicit time origin, and right-censoring treatment; it is not ordinary binary classification. Split by participant (never sample/aliquot), keep related records in one split, and fit preprocessing on training data only. Record dataset version, feature provenance, mappings, inclusion/exclusion criteria, missingness, label definition, and GDC release. TCGA has sparse/obfuscated timelines and incomplete treatment/follow-up, limiting causal and clinical conclusions; external validation is required. Site-held-out evaluation is useful only when site assignments are meaningful; synthetic-site performance does not establish real clinical generalization.

Keep all related shape assets and post-baseline observations in the same participant split; do not leak outcome labels into baseline predictors. Dashboard inclusion does not establish model eligibility: six handoff imaging patients lack split assignments. No connected prediction outputs or model execution are evidenced by the metadata export.

## Open questions for the snapshot / ML team
- Which survival time origin and event definition are scientifically appropriate, and what follow-up threshold is acceptable?
- Which available diagnosis, stage, demographic and molecular fields are most useful in a simple patient snapshot?
- Which variables are mandatory, what missingness is tolerable, and what external validation cohort is feasible?
- What versioning/reproducibility and refresh cadence are needed as GDC/TCIA collections change?
- Which exchange/output formats and vocabularies are preferred?
- Which annotation variants and asset revisions should a dashboard bundle select, with what adjudication and alignment policy? Formats/geometry are described by metadata, but binary validation, exact source-series links and conversion/viewer code remain open.

## Roadmap
1. **Phase 1 foundation**: reproducible GDC manifests and checksum-verified raw landing — implemented; the matched multimodal cohort is the canonical sample.
2. **Matched multimodal cohort**: select five LUAD and five LUSC participants present in TCIA CT metadata and GDC with open clinical, biospecimen, STAR counts, and masked mutation. The current definition and GDC manifests are in `cohorts/tcga_lung_multimodal.tsv` and `manifests/tcga_lung_multimodal_open.tsv`. GDC files are landed; TCIA DICOM is referenced only, not downloaded.
3. **Local vertical slice**: the separately approved Python/Delta metadata pilot for TCGA-50-5045 is implemented and exercised on the supplied ZIP plus pinned XML. It retains unresolved source-series/clinical alignment and absent binary states. Final all-domain model review and any broader physical implementation remain pending; no cohort expansion is approved.
4. **Parallel/next ML milestone**: define the survival task/label; build a participant-level analysis dataset, baseline survival model, and reproducibility/leakage checks. Model implementation remains downstream of this repository's current scope.
5. **After final model agreement**: implement harmonization, simulated clinics with controlled differences first, then intentional errors, Delta/orchestration and quality gates; publish the two versioned products. Preserve reference-only imaging and explicit asset availability.
