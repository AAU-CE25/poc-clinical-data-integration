# Project considerations and report sources

Last updated: 2026-11-11

Working notes for the final lung cancer research lakehouse PoC report. This file records requirements, evidence, design considerations and unresolved questions; it is not the final report or an approved implementation schema.

## Scope and evidence status

| Status | What is established |
| --- | --- |
| Confirmed requirement | Implement patient-linked data infrastructure. Final all-domain model agreement remains pending; a later, explicitly approved one-participant local prototype is a bounded exception, not agreement on the full lakehouse. |
| Confirmed downstream target | A dashboard uses patient-specific lung and tumor/nodule shapes extracted from CT and PET/CT to produce 3D models. This supersedes the earlier uncertainty between schematic and patient-specific visualization. |
| Inspected handoff metadata | The colleague's metadata export describes DICOM BINARY SEG inputs and STL outputs for TCGA-LUAD. Metadata inspection and the repository crosswalk establish one overlapping participant, not full cohort coverage. Actual binary objects, conversion code and viewer implementation remain uninspected; see the dated handoff evidence below. |
| Existing architecture decision | Three logical layers: Bronze raw -> Silver harmonized -> Gold published products. This does not select a cloud platform or deployment. |
| Approved documentation refinement (2026-10-29) | Update the proposed logical schema and directly coupled documentation for existing patient-specific SEG -> STL -> dashboard assets. This authorizes documentation only, not final model approval, physical schemas or implementation. |
| Proposed, pending final review | The revised diagrams, identity/time/revision/provenance contracts and asset-selection rules are review proposals. Exact physical entities, keys, mandatory fields and unresolved source/geometry/clinical semantics remain to be agreed. |
| Approved local prototype (2026-10-29) | The user selected "Start the local Python + Delta prototype (Recommended)": offline Python, `deltalake` and PyArrow for TCGA-50-5045 only, preserving Bronze inputs and publishing bounded Silver/Gold projections. No Spark/cloud, cohort expansion, molecular transforms, binary acquisition, mesh generation, dashboard, predictions or survival labels. |

Using existing segmentations does not automatically make segmentation generation, reconstruction algorithms or dashboard rendering infrastructure deliverables. The infrastructure must preserve the evidence and asset relationships needed by those downstream processes.

## Current repository foundation

The repository documentation and manifests describe a pinned sample selected on 2026-10-19, not a live inventory:

- Ten participants: five TCGA-LUAD and five TCGA-LUSC.
- Forty GDC files totaling 44,479,254 bytes, pinned to GDC Data Release 46.0.
- Clinical and biospecimen BCR XML, masked mutation MAF and STAR gene-expression files.
- Sixty-five CT series references across twenty studies; references do not establish local pixel availability.
- Raw landing/verification tooling and a separate one-participant local Delta prototype are implemented. Full Silver/Gold schemas, simulated feeds, orchestration and production products remain future work.
- Raw downloads are untracked and device-local. The repository does not establish that the colleague's segmentations, PET images or dashboard assets are present.

The original overview and imaging documentation excluded anatomy/segmentation entirely. The approved documentation refinement now distinguishes infrastructure for linking/versioning existing patient-specific segmentation/model assets from downstream generation, conversion algorithms, dashboard/rendering and dynamic time-aligned anatomy. The reference-only implementation has not gained those proposed capabilities merely because its documentation changed.

## Logical-model documentation decision (2026-10-29)

The user selected **"Update the logical schema and documentation only (Recommended)"** after reviewing the metadata handoff. At that step, the revised [imaging diagram](docs/data-models/data-model-imaging.md) and [shared contract](docs/overview.md#shared-identity-time-revision-and-provenance-contract) were documentation proposals only. The later approval below permits a limited local physical prototype, not final all-domain model agreement or renderer/segmentation implementation.

The rationale is to preserve `participant -> study -> SEG annotation -> content version -> segment -> derived asset` with exact source-series/instance references, rather than patient-only file pointers. Source study/series/SOP identity is separate from archive content revisions, declared/verified hashes and canonical immutable versions. Source-scoped patient mappings remain shared across domains; competing AI/radiologist annotations remain alternatives, not assumed visits or linear corrections.

The overview now separates clinical/event time, source/knowledge/ingestion/revision time and derivation time. It defines idempotent reruns, preserved corrections, input-version pinning and explicit selection/alignment/missingness for the Gold snapshot/dashboard bundle. A shared history contract does not select universal SCD2, event sourcing or full bitemporality. The second Gold product remains survival research with unresolved origin/event/censoring policy and label-leakage safeguards.

Geometry metadata must preserve frame, grid/axis convention, LPS/mm, units and transforms through model derivation. Unknown clinical alignment stays null; static patient-linked visualization is not a claim of longitudinal morphology or diagnostic accuracy. Clinical documentation clarifies the source's initial-pathologic-diagnosis age and preserves diagnosis/follow-up identities; biospecimen hierarchy, assay roles and pinned BCR XML/MAF/STAR mappings are unchanged.

Final agreement still needs source-series/instance and content-version evidence, representative SEG/STL bytes and conversion/viewer code, geometry/algorithm/dependency details, clinical provenance and diagnosis/alignment/selection rules. TCGA-50-5045 was the proposed pilot and is now the sole participant in the approved prototype below; no cohort expansion or replacement of the canonical sources is approved. The [dated metadata evidence](#colleague-metadata-handoff-reviewed-2026-10-29) and [remaining evidence list](#evidence-needed-before-final-model-agreement) remain applicable.

## Local prototype approval and measured results (2026-10-29)

Following the user's **"Start the local Python + Delta prototype (Recommended)"** selection, `lakehouse-pilot` implements a fixed TCGA-50-5045 vertical slice. It uses optional `deltalake`/PyArrow dependencies, not Spark or cloud. Full all-domain schema approval and broader implementation are still pending. [Run/read commands and physical projection details](README.md#local-python--delta-pilot) document the bounded contract.

The actual metadata ZIP was read locally with its recorded SHA256 checked; no runtime SEG/STL paths were extracted or downloaded. The participant's pinned Clinical Supplement (`890734e4-b2d1-44c7-a168-7abdb018573c`) passed its 39,329-byte size and MD5 `dde4c6edb5c062cc18f03488a704bb44` checks before XML parsing. Bronze preserves exact ZIP/XML/cohort/GDC-manifest/CT-manifest bytes under `data\lakehouse_pilot\bronze\<sha256>\`, with source hashes, file/release identity and execution/batch receipts. Clinical XML SHA256 is `6c74074ff26037a017b7e004b0c425ab2239ff38c204a08d3b6cb4300d4ad2e5`.

| Persisted Delta projection | Selected rows per publication (unchanged on rerun) |
| --- | --- |
| `silver\participants` | 1: reported FEMALE, initial-pathologic age 57 (source attributes retained). |
| `silver\clinical_facts` | 4 unreconciled records: initial diagnosis context, patient outcome, one BCR XML follow-up, one radiation treatment. These are not the three follow-up rows reported by the separate colleague checkpoint. |
| `silver\studies`, `silver\series` | 1 study; 4 series = 3 pinned CT references plus the SEG's own series. |
| `silver\annotations`, `silver\segments` | 1 annotation content revision; 2 segments, lung and FDG-avid tumour. |
| `silver\source_references` | 1 exact unresolved source series; modality and instance/frame references remain unknown. |
| `silver\model_assets`, `silver\asset_inputs` | 2 declared STL assets; 2 exact segment-revision input links; binary integrity remains `not_checked`. |
| `gold\patient_bundles` | One Delta record per distinct publication, with exact Silver row/table pins, raw source hashes, mapping/pipeline/code/dependency versions, limitations and null prediction/survival fields. |

The initial bundle ID is `5b0326e92ab378a059998caf685f9290c6402b77b4c46ee9919a2e36bbcc4f34`. Both actual CLI runs returned this same ID; all nine Silver tables and Gold remained at Delta version **0**, with unchanged row counts and no duplicate facts. Operational receipts appended for both runs. Runtime: Python 3.11.9, `deltalake` 1.6.6, PyArrow 23.0.1, `arro3-core` 0.9.1; mapping `pilot-1`, pipeline `local-delta-1`, code fingerprint `7b3354fc770f49df8fc22f6d131f3fe0b3d812532aae3a62b9aa057f592ae9a9`.

After final input-validation hardening of the initial implementation, two more real CLI runs used code fingerprint `e8deb7b1fff51a42859a497fcd8ea99d8c9979e61459b247d896ae15369d7c04` and both returned bundle **`b04689e85f5abb6cac00a1e50496601abaecefaa9667aff642131c313962b631`**. The first preserved an additional execution revision; the unchanged rerun added none. At that step, all tables were at Delta version **1**. Physical Silver row totals were participants 2, clinical facts 8, studies 2, series 8, annotations 2, segments 4, source references 2, model assets 4 and asset inputs 4; distinct fact counts remained the selected counts above. Gold retained two bundles, and the earlier version-0 bundle was read back successfully. These are historical implementation results; the later package-separation run below preserves both publications.

Clinical source nulls are preserved, not repaired: `stage_event/pathologic_stage` has procurement reason **Discrepancy**; clinical stage is **Not Applicable**; edition is **6th**. Initial-diagnosis offset is 0. Patient-level Dead / death offset 2174 is an unreconciled source observation, not a survival label; last-follow-up/last-known-alive remain null with source reasons. XML namespace, parent context, source text/attributes and negative/missing offset handling are retained in the projected subset.

Synthetic ZIP/namespace-aware XML fixtures exercise actual temporary Delta storage, exact row/schema/lineage, unchanged reruns, changed annotation history, AI/radiologist alternatives, multi-segment derivation, duplicates/orphans/contradictions, geometry/checksum failures, source-series mismatch, writer exclusion and failed-publication recovery. The full offline suite passed **71 tests**, including existing GDC behavior. Actual-input readback separately confirmed stage reasons, null scan alignment, unresolved source modality, declared-only mesh integrity and pinned bundle readability.

Physical projections are intentionally smaller than the full logical model: stable fact IDs and immutable revision IDs, explicit nullable Arrow types and append-only rows, not a general registry, all-domain migration system or scalable merge service. Imaging provenance revisions include the whole ZIP hash; repacking/changing the archive can create new provenance revisions without a new clinical acquisition. Gold is committed only after typed graph validation and pinned Silver readback. Per-table Delta writes are not cross-table transactions; failed writes can leave unpublished Silver rows, while prior Gold bundles stay pinned. Retain required logs/data; do not treat Delta time travel/VACUUM as durable domain history.

Remaining gaps have **not** been solved by this run: actual SEG/STL bytes, source-series/instance/modality resolution, clinical scan alignment, IDC release/version UUID, source licensing/DOI/query, algorithm/converter/dependency history and viewer/axis conventions. Pipeline dependency versions do not establish the colleague's conversion environment. The full clinical checkpoint's source archive/transforms remain absent; no rows were invented from its summaries. No binary verification, clinical validity, preferred annotation, longitudinal morphology, prediction or disease-state interpolation is claimed.

## Package separation decision and compatibility (2026-10-29)

The user selected **"Separate subpackages; keep existing commands and data locations (Recommended)"** to distinguish source extraction from lakehouse processing within one Python distribution. Canonical code now lives in `src\lakehouse_poc\extractors\` (barcode, cohort, manifest, landing, sample verification) and `src\lakehouse_poc\lakehouse\` (pilot input validation and Delta publication); tests mirror these under `tests\extractors\` and `tests\lakehouse\`. The [repository tree](README.md#repository-map) and `from lakehouse_poc.lakehouse.prototype import read_bundle` are current; the earlier runs above used the pre-split module layout.

All five command names and default `data\raw\gdc` / `data\lakehouse_pilot` locations are unchanged. No source data, manifests, schemas, mapping/pipeline versions, transformation or selection rules were changed. Extractors remain independent of optional Delta imports. The fingerprint now reads actual source-module locations for the two lakehouse modules and five extractor dependencies instead of assuming they are colocated; no missing-source fallback or fabricated unchanged fingerprint is used.

All **86 offline tests passed**, including five installed command `--help` checks from outside the checkout, installed entry-point mappings, import/discovery with optional Delta libraries blocked, and fingerprint path/dependency regressions. The relocated installed pilot ran twice on the same real ZIP/XML using unchanged default roots. Both returned bundle **`4bef59d7b6feafbc233438a0a9695ff4b073784f5987c4e7e5be86d96ca8aec8`**, code fingerprint `3f60ac980272d054d44d35a1fb18dd7b924b64ada7a0252a486e43c323b0fa17`. The first appended one execution revision; the second added no rows/commits. All nine Silver tables and Gold are at Delta version **2**: physical Silver totals participants 3, clinical facts 12, studies 3, series 12, annotations 3, segments 6, source references 3, model assets 6 and asset inputs 6; Gold holds three bundles. Stable fact identities and selected per-bundle counts are unchanged.

Both earlier explicit bundles (`5b0326e9...` and `b04689e8...`, full IDs above) remain readable and unchanged through the new import. Readback confirmed unchanged Arrow schemas, geometry, raw source hashes, stage null/reasons, null scan alignment, unresolved exact source-series/modality and declared-only mesh integrity. This is source organization plus honest execution lineage, not another patient/scan or new clinical/geometry evidence; no stored data/logs were moved, reset or removed.

## Student deployment alternatives (discussion only) (2026-10-29)

The local Python pipeline already writes queryable Delta storage, but it is not a running SQL server, table browser or BI interface. Deployment would place three responsibilities somewhere: the batch compute job, persistent raw/Delta/asset storage, and a chosen consumer/query layer. **At this discussion stage none was selected; the later local-direction choice below does not approve additional services, a query engine or a new API.**

| Alternative | Student-project tradeoff |
| --- | --- |
| Existing laptop / virtual environment | Simplest reproducible starting point; cost depends on existing hardware. Docker packaging could follow, but a container is neither persistent storage nor a lakehouse platform; mount a durable volume rather than keeping data only in a disposable container layer. |
| Single university/team VM | Useful for collaboration if university access is available; persistent disk and one writer fit the prototype. A scheduler and read-only Python/export/API consumer are optional future choices, not implemented services. Cost depends on the provided VM/storage access. |
| Managed Fabric lakehouse | OneLake, managed compute, SQL analytics and Power BI integration may suit a school with existing capacity and BI-focused goals. Confirm account, tenant/admin permissions and licensing/capacity rather than assuming student eligibility or unlimited availability. |
| Databricks Free Edition | An option for qualified noncommercial learning, not a full paid Azure workspace or guaranteed always-on demo environment. Serverless-only execution, fair-use quotas, restricted outbound domains, no SLA/security customization and possible deletion after prolonged inactivity constrain its use. |

Initial recommendation **for consideration**, before the local-direction choice below: make the local workflow reproducible first, or use one university VM for shared access. Fabric is attractive if the school already supplies capacity and Power BI is central. A trial/free tier should not be the only persistent copy or the sole dependency for a demonstration; keep durable local exports/backups and assess eligibility, export and security terms before uploading any nonpublic health data.

The current implementation uses `pathlib` local file I/O and a local `.writer.lock`; cloud object storage or a managed runtime requires explicit adaptation and approval, not merely a different output folder. Preserve source/record-version provenance and Gold input pins. Do not assume ordinary OneDrive/Git synchronization is safe active Delta storage. Convenient BI also needs a deliberate reporting projection/export from selected published records: the current nested Gold JSON is not plug-and-play reporting, and loading internal Delta Parquet part files directly ignores the transaction log, history and publication selection. No such reporting export or consumer layer is implemented.

Official sources consulted by the coordinating session on 2026-10-29:

- [Fabric trial](https://learn.microsoft.com/en-us/fabric/fundamentals/fabric-trial): currently a 60-day trial, subject to tenant/admin eligibility and capacity access. A Fabric (Free) user license does not itself supply paid compute capacity; trial expiration removes trial access and continuation requires capacity reassignment. Confirm licensing and retain independent backups.
- [Fabric lakehouse SQL analytics endpoint](https://learn.microsoft.com/en-us/fabric/data-engineering/lakehouse-sql-analytics-endpoint): automatic read-only T-SQL and Power BI connectivity for compatible lakehouse Delta tables. This managed endpoint is not present in the local setup and does not remove the need for a suitable reporting projection.
- [Databricks Free Edition limitations](https://learn.microsoft.com/en-us/azure/databricks/getting-started/free-edition-limitations): documents learning-use restrictions, serverless/fair-use limits, restricted networking, service/security limitations and inactivity deletion risk; assess actual eligibility and data/export terms.
- [Power Query Parquet connector](https://learn.microsoft.com/en-us/power-query/connectors/parquet): supports importing local Parquet exports for Power BI/Power Query, not interpreting an arbitrary collection of internal Delta part files as a correctly selected published table.

## Local direction and orchestration (discussion only) (2026-10-29)

The user stated **"Okay lets go with local. What about using datadog/dbt/spark stack?"**, then clarified **"I meant orchestration - since we will simulate clinic centers A,B,C we will have recurrent \"data jobs\"?"** Local deployment direction is now selected; the orchestration discussion concerns **Dagster**, not Datadog monitoring. This does **not** approve installing/configuring Dagster, dbt or Spark, implementing clinic feeds, choosing schedules/timezones/frequencies or deciding publication policy. No Datadog account, hosted observability or external telemetry is selected or authorized.

Proposed batch flow: synthetic clinic A/B/C exports -> independent Bronze validation/landing -> source-specific mapping/harmonization -> shared Silver -> quality-gated Gold. Keep simulation/export generation separate from ingestion, with settings, seeds and the test oracle independent of transformation assumptions. Clinics share the cohort: their exports are not independent patients or real TCGA sites.

**Roles:** Dagster would orchestrate dependencies, run status, retries and reruns; Python performs source-specific parsing/mapping; optional dbt supplies SQL models/tests/docs only with a compatible engine/adapter; optional Spark supplies compute/SQL; Delta persists tables. The current Python + `deltalake` pilot remains. No performance need for Spark is demonstrated: orchestrating existing Python jobs first is the smallest student step to consider; add dbt/Spark only for explicit learning or SQL needs, not automatically as a whole stack.

Manual runs, time schedules or delivery/file-arrival sensors could trigger recurring batches; recurrence does not require streaming or Kafka. Local schedule/sensor automation needs running Dagster services, persistent run state and an awake host; its UI is not a database/query layer. Batch/source/content IDs and mapping versions must still enforce data-layer idempotency: orchestrator run keys cannot prevent replayed/retried batches from inventing observations/timepoints by themselves. Concurrent A/B/C source processing does not authorize parallel writes into the current single-writer Delta root.

Gold policy for missing, delayed or failed clinic batches remains open: neither partial publication nor waiting for all three is agreed. Failures must stay visible rather than being silently dropped. This is explanatory groundwork, not implementation approval.

Official references inspected by the coordinating session on 2026-10-29: [Dagster schedules](https://dagster.io/docs/guides/automate/schedules) describe interval/cron automation; [Dagster sensors](https://dagster.io/docs/guides/automate/sensors) describe delivery/event polling, run keys and cursors. [Spark SQL](https://spark.apache.org/docs/latest/sql-programming-guide.html) explains compute/SQL responsibilities; [dbt Spark setup](https://docs.getdbt.com/docs/core/connect-data-platform/spark-setup) describes engine/adapter connectivity, but currently resolves to version-specific v2 beta documentation. Versions and adapter compatibility remain to be selected, not assumed from "latest."

## Colleague metadata handoff reviewed (2026-10-29)

The coordinating session inspected the export's metadata rows and structures read-only and compared imaging patient IDs with the current repository cohort. This partially resolves the earlier unknown formats, annotation structure and patient overlap. It does not establish that the referenced binary assets exist, that their hashes match, or that clinical or geometric interpretations are valid.

### Evidence package and imaging coverage

Source evidence: `VHT_Data_Metadata_Export_9252.zip`, 36,236 bytes; SHA256 `54cfed7a490efc0cc40410a9ad3b055a787b81d9a64c26ad21bc482f0234a634`.

The ZIP contains nine metadata files: `README.md`, `SOURCE_INVENTORY.json`, `clinical_table_schema.csv`, `cohorts.json`, `dataset_summary.json`, `imaging_manifest.json`, `imaging_metadata.csv`, `patient_coverage.csv` and `segment_metadata.csv`. It contains no DICOM, STL, raw CT/PET, full clinical tables, clinical source archive, transformation notebooks, model outputs or predictions. Relative runtime file paths refer to a separate handoff, not files included in this ZIP.

| Metadata evidence | Finding and interpretation |
| --- | --- |
| `cohorts.json` | TCGA-LUAD only; no TCGA-LUSC is represented. These are the colleague's dataset counts, separate from the repository's ten-participant sample. |
| `imaging_manifest.json`, `imaging_metadata.csv` | Manifest `schema_version=1`; the property named `studies` contains 36 annotation-object records, not 36 distinct studies. There is one CSV row per SEG object with a unique source SOP key: 22 imaging patients and 28 distinct `(cohort, patient, study)` identities. |
| `segment_metadata.csv`, manifest mesh references | 70 segment rows: 36 `Lung` (role `lung`), 19 `FDG-Avid Tumor` (role `tumour`) and 15 `Nodule` (role `nodule`); 70 mesh references. These are not 70 lesions or 70 independent patient scans. |
| Imaging group metadata | `fdg`: 20 objects / 18 patients; `nodules`: 16 objects / 10 patients; six patients occur in both groups. Two objects contain lung only: TCGA-38-6178 in the FDG group and TCGA-50-8459 in the nodule group. Missing tumor/nodule annotations do not establish absence of disease. |
| Algorithm and creator metadata | Algorithms are `BAMF-Lung-FDG-PET-CT` and `BAMF-Lung-CT`. Object classifications: 33 `AUTOMATIC`, three `SEMIAUTOMATIC`; segment classifications: 64 `AUTOMATIC`, six `SEMIAUTOMATIC`. |
| Correction variants | The three semiautomatic objects have `SeriesDescription` explicitly identifying radiologist correction: two for TCGA-17-Z059 (radiologists 1 and 2), one for TCGA-50-8460 (radiologist 2). Multiple annotation sets can share one study. Preserve variants and creator evidence without inferring chronological supersession, automatic preference for a correction, persistent lesion identity or a new clinical visit. |

Across the 36 `SOURCE_INVENTORY.json` records, source/CSV/manifest SOP sets agree; patient, study, series and recorded source SHA256 values agree with the manifest. There are no duplicate annotation keys, duplicate `(annotation identity, segment number)` keys or orphan segment records in these files. All manifest source hashes match the inventory's metadata strings. These are cross-file metadata consistency findings, not verification of binary availability, binary checksums, DICOM contents, pixels or clinical accuracy.

### Clinical metadata, timing and provenance

The prepared clinical CSV rows themselves are not included. Counts below distinguish exported coverage rows from summary/schema claims.

| Evidence | Finding and implication |
| --- | --- |
| `dataset_summary.json`, `clinical_table_schema.csv` | Prepared baseline: 585 rows / 585 patients; anatomy: 585 / 585; timeline: 2,461 rows / 521 patients; splits: 499 / 499. |
| `patient_coverage.csv` | Actually contains 585 patient rows; follow-up counts sum to 2,461 over 521 patients, with 499 split flags and 22 imaging flags. Six imaging patients have no split assignment. Dashboard inclusion is not model eligibility; do not silently assign splits. |
| Handoff `README.md` | Reports 299 training / 100 validation / 100 test patients. Actual split assignments were not exported, so these three counts were not independently recomputed. |
| `clinical_table_schema.csv` | Reports 807 of 2,461 timeline rows missing day and 1,241 missing `disease_response`; baseline age missing for 82 of 585 and stage for 71 of 585. These are schema-reported missingness counts, not a review of the prepared clinical rows. |
| Clinical field semantics | `index_date` is a label such as `Diagnosis`, not a calendar date. Age units and upstream semantics remain unresolved. Retain `follow_up_id` and `diagnosis_id`; several follow-ups can share a day. Missing response flags and conflicts must not be dropped or silently adjudicated. |

All 36 imaging `clinical_day` values are null; `date_note` says the de-identified date is not aligned to clinical replay. Although `study_date` exists, it must not be used as an actual calendar anchor for clinical relative days. The handoff README explicitly says the scan is not updated when the timeline slider moves. This is patient-linked anatomy with unknown clinical alignment, not validated longitudinal morphology. Diagnosis-region/lobe anatomy is undated context, not current tumor coordinates. Retain null alignment: it does not prevent static visualization or metadata model design, but it does prevent claims of time-aligned anatomy.

`dataset_summary.json` states that prepared baseline/timeline/split tables came from an existing checkpoint and were not regenerated. The named source archive, `clinical.project-tcga-luad.2026-10-02.tar.gz`, and original transformations are absent. End-to-end raw-to-table provenance is therefore not established. Treat this as a distinct source/derivation until upstream provenance is confirmed; it is not interchangeable with the repository's pinned BCR XML source/release.

### Geometry and derivation contract

The export describes DICOM BINARY SEG inputs and STL outputs; actual binaries remain unverified. All 36 annotation records carry `frame_of_reference_uid`, a `referenced_series_uids` list with at least one member, source LPS coordinates in mm, spacing, reconstruction origin, `index_to_lps_matrix`, algorithm/label information, source hashes, `preparation_fingerprint` and mesh hashes.

The handoff README says the viewer converts all surfaces together from LPS to RAS. This is a documented coordinate contract, not independently verified implementation: the renderer is not included. Preserve matrices and spacing with their coordinate/array conventions, frame-of-reference information and source-series links; shared patient identity is not evidence of spatial compatibility.

All recorded preparation methods are `marching_cubes level 0.5, zero-padded, unsmoothed`. Recorded slice spacing ranges from 1 to 10 mm; preserve resolution limitations rather than implying clinical geometric accuracy. Conversion code and dependency versions are absent. Preparation fingerprints and mesh hashes alone do not prove reproducible conversion; the README notes that regenerated mesh bytes can differ across dependencies. The [DICOM SEG spatial rules](https://dicom.nema.org/medical/dicom/current/output/chtml/part03/sect_A.51.html) and [segment identity rules](https://dicom.nema.org/medical/dicom/current/output/chtml/part03/sect_C.8.20.4.html) remain relevant to validating these relationships.

### Crosswalk to the pinned repository cohort

Exactly one of the ten participants in `cohorts/tcga_lung_multimodal.tsv` overlaps the export's imaging patients: **TCGA-50-5045**. Its metadata describes one annotation set, one study, three follow-up rows and a split flag. The other four repository LUAD participants (TCGA-38-4628, TCGA-38-4629, TCGA-50-5044 and TCGA-50-5051) and all five LUSC participants are absent from this SEG export. Molecular/biospecimen coverage for the other 21 imaging patients has not been verified.

TCGA-50-5045 was proposed and subsequently approved for the bounded local metadata pilot above, not for cohort expansion or reselection. Its annotation uses `BAMF-Lung-FDG-PET-CT` and contains lung and tumour, with no nodule segment.

| Pilot metadata identifier | Value and crosswalk status |
| --- | --- |
| Study UID | `1.3.6.1.4.1.14519.5.2.1.6450.9002.307623500513044641407722230440`; present in `manifests/tcia_tcga_lung_ct_references.tsv`. |
| Referenced source series UID | `1.3.6.1.4.1.14519.5.2.1.6450.9002.153656053913830468360757490470`; absent from the repository's CT-only manifest. |
| SEG SOP UID | `1.2.276.0.7230010.3.1.4.17436516.2898461.1720649005.696970`. |
| SEG series UID | `1.2.276.0.7230010.3.1.3.17436516.2898461.1720649005.696969`. |
| Recorded source SHA256 | `34206b2eb612e6ff08be6ea6befb207ee61763afe863088f23fce60e4b22143c`; a metadata value, not a binary checksum verified during this review. |

A patient/study match does not complete exact source-series verification. Do not substitute another CT series or infer the missing source series' modality from the algorithm name or the repository manifest's CT-only scope.

### Implications for model agreement

The handoff supports the proposal `patient -> study -> annotation -> segment -> derived asset`, with explicit source-series links and preserved annotation variants. It is evidence for refining the model, not an approved replacement canonical database or a finalized physical schema.

IDC release and authoritative content-version object UUIDs remain unrecorded; UUID-like inventory path names are not sufficient evidence of those identifiers. Apply the [IDC versioning distinction](https://learn.canceridc.dev/data/data-versioning) rather than promoting paths or DICOM UIDs to content-version identities. Likewise, [Delta table history and retention](https://docs.delta.io/delta-utility/) cannot supply missing source provenance or derivation history.

## Architecture considerations

| Consideration | Rationale and report implication |
| --- | --- |
| Three logical layers | Bronze preserves original inputs, Silver harmonizes shared patient-linked records, and Gold publishes consumer-oriented products. Parsing is a processing step, not a mandatory fourth persisted layer. |
| Native files versus tables | Keep original DICOM, segmentation, mask and mesh/model payloads in file/object storage. Store structured metadata, relationships, provenance and derived measurements in tables. A lakehouse does not require binary payloads inside Delta rows. |
| Batch processing | The current sources are curated archive releases and file exports. Streaming is not an established requirement. |
| Technology choices | Delta is proposed for structured Silver/Gold tables. Medallion organization, table format, orchestration and cloud/deployment are separate decisions. |
| Controlled publication | Delta commits are per table; logical foreign keys require quality checks. Published products must identify compatible input versions rather than assume a multi-table transaction. |
| Asset availability | Displaying an existing mesh does not necessarily require downloading every original CT/PET volume. Preserve source-image references, provenance and explicit availability; a remote URL is not a guarantee of lasting access. |

## Model review considerations

### Shared identity and clinical context

- Keep the four domains: clinical, biospecimen, molecular and imaging. `PARTICIPANT` and `ALIQUOT` represent shared identities, not separate copies in each domain.
- Verify TCGA barcode/GDC case/TCIA/IDC links using source-scoped identity mappings and cohort metadata. DICOM `PatientID` is not globally unique.
- Matching a patient does not establish that two records refer to the same scan, lesion, cancer occurrence or timepoint.
- The revised clinical sketch keeps the explicit source field `age_at_initial_pathologic_diagnosis` on the participant, not an age applicable to every diagnosis; treatments remain participant-linked. Index-diagnosis, cancer-occurrence and diagnostic-statement selection still need agreement before assuming disease-specific associations.
- Preserve clinical versus pathological stage, staging edition and available assessment time. Treatment, specimen and lesion links must reflect evidence; unknown associations should not be invented.

### Biospecimen and molecular models

- Preserve participant -> sample -> portion -> analyte -> aliquot. Multiple samples or aliquots do not prove separate collection timepoints.
- Preserve tumor versus normal material and assay-input roles. One multi-case MAF file must not be assigned wholesale to one patient.
- Independently sorted semicolon-separated identifiers in manifests must not be paired positionally. Verify associations using source metadata and the material hierarchy.
- Keep genome build distinct from gene-model version; retain full versioned gene identifiers, source filters and workflow context.
- Raw counts, TPM, FPKM and other expression measures are not interchangeable. STAR `N_*` rows are summary records, not genes.
- A patient-level molecular result does not establish that a specific imaged nodule was sampled or genetically characterized.

### Segmentation and dashboard assets

The revised proposed imaging model now describes annotation/content revisions, segments, source-image links and derived assets alongside studies/series. Responsibilities for final review are:

| Concept | Information to preserve |
| --- | --- |
| Source imaging | Patient link, study/series/instance identifiers, modality, available acquisition-time context and source availability. |
| Segmentation asset | Original file/reference and format, source-image relationships, content version, creator/algorithm information, license and provenance. |
| Individual segment | Identity within its segmentation, reported anatomy/property, semantic code/label and laterality where available. |
| Dashboard model asset | File location and format, source segment relationships, conversion version, coordinate convention, units and applied transforms. |

These are conceptual responsibilities, not an approved one-table-per-concept schema.

- A DICOM SEG can contain multiple segments. Do not equate one segmentation file with one tumor, or require one mesh per patient.
- For DICOM SEG, `SegmentNumber` is unique within its segmentation instance, not globally. A persistent lesion identity across scans needs separate correspondence evidence.
- Lung anatomy, nodules and reported tumors are different semantic categories. A nodule segmentation does not by itself prove malignancy.
- Source-image relationships can involve multiple images. Do not assume one segmentation always derives from exactly one series without inspecting the source.
- Retain frame-of-reference information and any registration/coordinate transforms needed to align assets. CT, PET and converted meshes must not be assumed spatially compatible merely because they share a patient.
- DICOM segmentations may legitimately have different sampling or extent from their source images when correctly spatially referenced. Identical array dimensions are not a universal alignment requirement.
- Preserve original segmentation files and the provenance of any conversion to masks or meshes. The inspected export describes DICOM BINARY SEG inputs and STL outputs, plus an LPS-to-RAS viewer contract; actual binaries, conversion/viewer code and final dashboard acceptance requirements remain unverified.

## Time, revisions and reproducibility

| Dimension | Meaning | Important distinction |
| --- | --- | --- |
| Clinical time | When a scan or clinical observation occurred; a date or offset with a defined origin and precision when available. | Retrieval and processing dates do not establish patient chronology. |
| Derivation time | When a segmentation, measurement or mesh was generated or revised. | A newly generated shape from an older scan does not describe new anatomy. |
| Knowledge/record history | When the source or lakehouse received or corrected a fact, with source-update and ingestion times distinguished where available. | A corrected observation is not automatically a new clinical event. |
| Source content version | The exact archive release and object content used. | DICOM UID, download URL and content revision are different identifiers. |
| Published product version | A reproducible selection of clinical records, assets, mappings and derivation versions. | Independently selecting the latest row from every table can mix incompatible inputs. |

- Keep missing times unknown. Preserve source offsets, their origin and precision instead of manufacturing calendar dates.
- Define stable record identities, correction/reconciliation rules and idempotent reruns before implementation. A universal SCD2, event-sourcing or fully bitemporal implementation has not been selected.
- IDC objects can change without changes to their DICOM UIDs. Pin the IDC release and retain relevant content-version UUIDs and checksums, alongside source identifiers.
- Preserve GDC release/file identity and processing/mapping versions so cross-source products can be reproduced.
- Delta time travel depends on retained logs/data and `VACUUM` policy. It is not a replacement for explicitly retained domain observations and revisions.

**Example:** a scan acquired in March, segmented in April and re-segmented in May represents one acquisition timepoint with different derived assets, not three disease timepoints.

## Provenance, quality and research limits

- Retain source system, source record/file identity, batch, mapping version, ingestion time and observed/derived/synthetic origins. Where an export mixes observed biology with a synthetic wrapper, preserve that distinction.
- Keep simulated clinic IDs separate from TCGA tissue source site and sequencing/characterization center. Simulated exports of one patient are not independent patients or evidence of real multi-site generalization.
- Preserve original codes, units and missingness reasons. Missing treatment, mutation or measurement is not equivalent to no treatment, wild type or zero.
- Check identity consistency, parent/child relationships, duplicate keys, asset references and content integrity before publication. Keep unresolved links visible rather than guessing.
- The existing patient snapshot is assembled from observations; it is not necessarily a coherent single-timepoint patient state. A dashboard bundle needs explicit selection rules, exact asset versions and missingness/time context.
- Survival research remains a separate product. Its time origin, event definition and censoring policy are unresolved; labels must remain separate from baseline predictor information.
- Keep all records and derived assets for one participant together in ML splits, and fit preprocessing only on training data.
- TCGA timelines and follow-up are incomplete or de-identified. The PoC does not establish clinical validity, causal effects or clinical decision-support readiness.
- Preserve licenses, attribution, source DOIs and access class for each asset. The current PoC is based on open-access sources, not authorization to ingest controlled data.
- FHIR/mCODE, OMOP and other exchange/analytics standards are possible interfaces or projections; they have not been selected as a replacement for the four-domain canonical model.

## Evidence needed before final model agreement

The metadata handoff partially resolves format, label, coordinate-contract and cohort-overlap questions. Remaining evidence and decisions are:

- Exact source collection, extraction query/selection criteria, IDC release, authoritative content-version object UUIDs, licensing and source DOIs. Inventory paths resembling UUIDs must not be treated as authoritative IDC version IDs without metadata evidence.
- One actual pilot SEG and its generated STL, plus preparation and viewer conversion code, to verify binary availability/checksums, segment/source references and geometry. Downloading every full original CT/PET volume is not a prerequisite for metadata schema design.
- Source-image instance references and raw source-series metadata, including modality and any registration/transforms. In particular, resolve the pilot source-series mismatch rather than substituting a different CT series.
- Algorithm/conversion code and dependency versions, creator/correction chronology and ownership/versioning of conversion. Confirm final dashboard requirements against the documented STL, LPS/mm and joint LPS-to-RAS contract; do not infer chronology or preferred variants.
- Clinical source archive and preparation code for end-to-end provenance; resolve age units, diagnosis/follow-up identities, response conflicts and missingness without silently normalizing away uncertainty.
- Agreed diagnosis/lesion semantics, clinical alignment, temporal/correction policies, product selection rules and mandatory versus optional fields. Alignment is currently unavailable: retain null and allow appropriately labeled static visualization/model work, not invented clinical timing.
- Any broader cohort scope beyond the approved TCGA-50-5045 metadata pilot. Only this participant overlaps the current sample; no expansion/reselection is approved, and molecular/biospecimen coverage for the other imaging patients remains unverified.

Broader lakehouse implementation remains deferred until the final model is agreed. The implemented local prototype is a bounded approval, not approval of the all-domain physical schema, platform or expanded scope.

## Annotated external sources

| Site | Short description and relevance |
| --- | --- |
| [NCI GDC API](https://api.gdc.cancer.gov) | Source of clinical, biospecimen and molecular metadata/files. Manifested IDs and releases support reproducible acquisition. |
| [TCGA barcode documentation](https://docs.gdc.cancer.gov/Encyclopedia/pages/TCGA_Barcode/) | Explains participant/material barcode components and site/center distinctions; useful for identity and specimen lineage. |
| [TCIA TCGA-LUAD collection](https://www.cancerimagingarchive.net/collection/tcga-luad/) and [TCGA-LUSC collection](https://www.cancerimagingarchive.net/collection/tcga-lusc/) | Radiology collection descriptions and attribution context. Collection membership does not guarantee matching segmentations or temporal coverage. |
| [IDC portal](https://portal.imaging.datacommons.cancer.gov/) | Discover imaging and derived analysis objects. Portal availability is not evidence that the required assets exist for our cohort. |
| [IDC DICOM segmentations](https://learn.canceridc.dev/dicom/derived-objects/dicom-segmentations) | Explains multi-segment SEG objects, segment-level metadata and conversion to other representations; distinguishes segmentation content from a dashboard mesh. |
| [IDC data versioning](https://learn.canceridc.dev/data/data-versioning) | Explains releases, stable DICOM UIDs and content-version-specific IDC UUIDs. Central to pinning reproducible assets instead of relying on `idc_current`. |
| [IDC BigQuery tables](https://learn.canceridc.dev/data/organization-of-data/bigquery-tables) | Documents patient/object identifiers, source metadata, UUIDs, checksums, URLs and licensing fields. Useful for building a provenance-rich manifest. |
| [DICOM Segmentation IOD](https://dicom.nema.org/medical/dicom/current/output/chtml/part03/sect_A.51.html) | Defines segmentation/source-image spatial relationships and frame-of-reference requirements. Explains why matching patient IDs or array sizes is insufficient for alignment. |
| [DICOM Segment Description](https://dicom.nema.org/medical/dicom/current/output/chtml/part03/sect_C.8.20.4.html) | Defines instance-local segment numbers, labels, semantic properties and algorithm type. Supports correct segment identity and interpretation. |
| [Delta Lake utility commands](https://docs.delta.io/delta-utility/) | Documents table history and `VACUUM` retention. Supports the distinction between technical table versions and durable clinical/asset history. |

Official documentation can evolve. Record the actual source release and selected object versions in ingestion manifests; illustrative release numbers on documentation pages are not guarantees of the latest release.

## Repository evidence reviewed

Links below identify the repository revision inspected during the initial review (`668e1a9`), rather than silently following later changes. The dated colleague-handoff section separately records its archive-entry evidence and current-cohort crosswalk; those findings are not claims about files included in this revision:

- [Project overview](https://github.com/AAU-CE25/poc-clinical-data-integration/blob/668e1a9/docs/overview.md): scope, stack rationale, temporal/source limitations and roadmap.
- [Architecture diagram](https://github.com/AAU-CE25/poc-clinical-data-integration/blob/668e1a9/docs/diagrams/architecture.md): chosen three-layer design, storage tradeoffs and publication constraints.
- [Clinical model](https://github.com/AAU-CE25/poc-clinical-data-integration/blob/668e1a9/docs/data-models/data-model-clinical.md): participant-linked diagnoses, treatments, outcomes and separate survival labels.
- [Biospecimen model](https://github.com/AAU-CE25/poc-clinical-data-integration/blob/668e1a9/docs/data-models/data-model-biospecimen.md): material hierarchy, identity, timing and measurement caveats.
- [Molecular model](https://github.com/AAU-CE25/poc-clinical-data-integration/blob/668e1a9/docs/data-models/data-model-molecular.md): assay inputs, mutation/expression results and source-association rules.
- [Imaging model](https://github.com/AAU-CE25/poc-clinical-data-integration/blob/668e1a9/docs/data-models/data-model-imaging.md): existing reference-only study/series scope and retrieval-date semantics.
- [Data sources](https://github.com/AAU-CE25/poc-clinical-data-integration/blob/668e1a9/docs/data-sources.md): pinned cohort/manifest context, source formats and access limits.
- [Simulation and harmonization](https://github.com/AAU-CE25/poc-clinical-data-integration/blob/668e1a9/docs/simulation-and-harmonization.md): source immutability, clinic namespaces, mapping and research quality considerations.

## Maintenance for the final report

Update this file as evidence arrives or decisions are agreed. Record the date, decision, rationale and supporting reference. Keep unresolved assumptions visible, distinguish implementation from plans, and add actual results only when produced.

## Five selected dashboard patients: verified local acquisition (2026-11-11)

The user requested **only TCGA-50-6590, TCGA-50-5941, TCGA-50-5072, TCGA-J2-A4AD and TCGA-J2-A4AG**. This run reused the already integrated `feature/dashboard-integration` checkout at `ad1bacd`, its `full_cohort` filtered-plan helpers, existing `prepare_imaging.decode_seg` version 1.1 and unchanged Silver/Gold contracts. No second adapter, new schema, full-cohort import or lakehouse migration was introduced. The earlier sections above remain historical evidence, not the scope of this run.

| Selected patient | Clinical source records | Imaging studies / annotation sets | Verified local STL roles | Publication ID prefix |
| --- | ---: | ---: | --- | --- |
| TCGA-50-6590 | 5 | 1 / 1 | Lung, tumour | `9c2f7547324d5bd0` |
| TCGA-50-5941 | 6 | 1 / 1 | Lung, tumour | `bfb414194afa535e` |
| TCGA-50-5072 | 8 | 2 / 3 | Lung/tumour set and two lung/nodule sets | `cc9be850b9e6fd62` |
| TCGA-J2-A4AD | 3 | 1 / 1 | Lung, tumour | `f75a58c7262aad75` |
| TCGA-J2-A4AG | 4 | 1 / 1 | Lung, tumour | `7bc943c2e722cbf6` |

Actual acquisition was **five open GDC Clinical Supplement BCR XML files (243,650 bytes) and seven existing IDC BINARY SEG objects (8,722,800 bytes)**: 8,966,450 source bytes downloaded, no pre-existing selected sources to reuse. Exact patient/project/case UUID, file association, XML size/MD5/SHA256 and parsed identities were checked. The saved GDC status identifies **Data Release 46.0, August 10, 2026**. Case/file queries and clinical download URLs were restricted to the five-ID allowlist.

The seven bundled annotation series were resolved in the official **IDC v25** index and each exact series UUID prefix was authoritatively listed before its single object was fetched. Receipts retain object URLs/keys, bytes, MD5, declared SHA256, patient/study/SEG-series/SOP/frame identity, source references and IDC provenance. All seven index rows report initial/revised IDC version **19**, **CC BY 4.0**, DOI **10.5281/zenodo.8345959**. SEG series are not misidentified as their referenced CT/PET source series. No source CT/PET volumes, other annotation variants, biospecimen or molecular files were acquired.

The existing unsmoothed, zero-padded marching-cubes decoder generated **14 STLs (72,693,176 bytes)** in the paths already declared by the bundled metadata. All seven SEG and fourteen STL SHA256 values match that unchanged export; source grids, affine transforms, LPS/mm and frame/reference identities were checked. The original 36-record imaging manifest was not rewritten or filtered in place. The metadata ZIP remains SHA256 `54cfed7a490efc0cc40410a9ad3b055a787b81d9a64c26ad21bc482f0234a634`.

Only these five patients were published into the existing dashboard's default `database\data\lakehouse_pilot`: **five Gold bundles, 26 clinical facts, six imaging studies, seven annotation revisions and fourteen model assets**. Full bundle IDs, filtered reproducible GDC plan, acquisition receipts, preparation/readback results and replay evidence are under ignored `database\data\selected_patients\dashboard_five\`. The full-cohort plan was not created or modified.

Five existing **out-of-fold** prediction records were selected from the packaged export without changing their content or IDs, independently matched to the archived curves/horizons and fold assignments, and published to the existing prediction table. No training, inference or executable model loading occurred. Git's Windows checkout uses CRLF for the fold-map CSV and feature-pipeline source: their committed LF blobs match the recorded source SHA256, and local bytes were verified to differ only by that lossless checkout conversion; no artifact or recorded hash was rewritten.

Actual Delta pin/hash readback and Python dashboard widgets verified all five patients, all seven selectable annotation sets, all fourteen surfaces and all five survival curves, including the verified-3D filter and refresh. This is not a browser-rendering test. An exact replay reused five XML files, seven SEG objects and fourteen STLs, downloaded **zero source bytes**, added zero prediction records, and retained identical bundle IDs, table versions and row counts. Hash readback confirmed **185 pre-existing files unchanged**, including the original raw/Delta history, imaging, ML artifacts and notebook cells/outputs. The live Jupyter process was not restarted or stopped.

Open the existing `Visuals\06_lakehouse_dashboard.ipynb` from `Visuals` and use **Refresh patients**. For TCGA-50-5072, the **Scan** selector exposes its three annotation sets across two studies. The current editable database package was repointed within the existing `.venv` because it initially could not import this branch's `full_cohort` module; no global dependency install or notebook edit was needed.

**Limits preserved:** clinical stage remains unrecorded with source reason `Not Applicable`; follow-up counts are source records, not necessarily dated visits, and conflicting/missing outcome observations remain unreconciled. Scan-to-clinical alignment is `unknown_unaligned`; a nodule label does not establish malignancy. Survival outputs remain retrospective TSV-derived research results with `patient_identity_only` binding and null `input_bundle_id`/clinical availability dates, not predictions generated from the newly downloaded XML. No clinical-completeness or clinical-readiness claim is made. No other patients were downloaded/prepared/published, existing other-patient data was preserved, and no branch switch, staging, commit, push or PR occurred.

## Simulated clinic clinical slice: approved and verified (2026-11-11)

After creating `feature/data-infrastructure` from the integrated branch, the user selected **simulated clinic feeds and clinical harmonization**. The approved scope was clarified to **demographics and diagnosis only**, separate selectable A/B/C snapshots, and an intentionally omitted field restored from the original source in a later export. Outcomes/treatments, new patients/downloads, scheduling, further Git operations and production architecture were not approved.

The implementation reuses `pilot_inputs.clinical_projection`, the existing single-writer/content-addressed Bronze and append-only `prototype` publisher, and its pinned graph reader. Source transports are a standard-library-only extractor; a bounded lakehouse module handles explicit mapping, typed validation, audit and manual jobs. Two auxiliary Silver tables, `clinic_identity_mappings` and `clinic_validation_results`, were approved; the nine existing graph schemas and Gold row schema were not migrated. The public reader verifies synthetic profile/audit/source pins and still reads legacy publications.

| Verified result | Measured evidence |
| --- | --- |
| Initial clinic batch | 15 separately labeled clinical-only publications: five canonical patients represented in A plain NDJSON, B long-form CSV and C namespaced XML. Each selects one participant and one existing diagnosis context, not a new clinical assessment. |
| Exact replay | Identical publication IDs, table versions and row counts. No new graph, audit or Gold rows/Delta commits; operational attempt receipts may append. |
| Correction | B-001 revision 1 omits initial-pathologic age with explicit synthetic missingness; revision 2 restores the original recorded **72**, pinning the old export hash. Both bundles and raw exports remain readable. Stable participant/diagnosis fact IDs remain unchanged; provenance revisions differ. |
| Rejected feeds | Separate unmapped-code and unmapped-identity examples are retained in Bronze with visible rejection reasons. A valid-plus-invalid batch publishes no clinical/Gold rows. Exact rejected replay adds no audit rows or commits. |
| Shared physical totals afterward | 21 participants, 42 clinical facts and 21 Gold bundles = the original five real bundles plus sixteen synthetic publications. Identity mappings: 15 rows; validation: 18 rows = fifteen initial valid, one valid correction and two rejected examples. |
| Real imaging projections | Unchanged table versions/counts: six studies, seven annotations, fourteen segments, fourteen model assets and fourteen asset-input links. The synthetic profile does not select/rewrite imaging. |
| Preservation | **198 original immutable files** remained size/hash-identical, **eight original bundles** across the shared and historical root-pilot stores remained checksum-identical/readable, and both original receipt prefixes were retained. The user's existing report notes are preserved before this appended section. |
| Focused automated evidence | **87 tests passed** across independent transport/clinical fixtures, temporary-Delta replay/correction/mapping/quarantine/recovery, legacy producer/patient isolation and targeted dashboard/browser/prediction tests. |
| Actual consumer evidence | Fresh Python widgets/readers verified synthetic labels, original-vs-wrapper values and no cached prediction loading for synthetic snapshots. This was not a browser-rendering test or a change to the live Jupyter kernel. |

Correction bundle IDs:

- Revision 1, omitted age: `0cf6f03cfab6a775f4ca8877ac29635a1c6b1143cb772872d863039509fafc9a`.
- Revision 2, restored original age: `952ec813ba1d2d62d950e22e13711c1c5c5fb019e6face25b9fc5ff5c2383a1b`.

Reproducible exports, initial/correction/replay/rejection reports and preservation evidence are under ignored `database\data\simulated_clinics\clinical_v1`. [Manual commands](README.md#simulated-clinic-clinical-slice) and [source contracts](docs/simulation-and-harmonization.md#implemented-demographicsdiagnosis-slice) distinguish new functionality from broader historical proposals. Runtime files remain local/untracked; this does not commit clinical data to Git.

**Important considerations:** local aliases and diagnosis aliases are synthetic wrappers, not real treating clinics, TCGA TSS values, new biological observations or established occurrence correspondence. Rows use derived/synthetic wrapper provenance with original observed GDC values/text/attributes/missing reasons retained separately. Clinical stage remains source-null; no silent filling, adjudication, temporal alignment, clinical validity or FHIR/mCODE conformance is claimed. No random generation or generator-derived expected oracle is used.

Mappings are immutable by version and exact content; old publications use their stored mappings/audit pins. A `valid` audit row is preflight evidence, not a publication-success claim. Delta writes remain per table: recover storage failures with reported completed subsets and replay, not deletion/reset/VACUUM. Recurrent scheduling remains a later decision.

No new dependencies, source acquisition, SEG/STL preparation, prediction publication, inference/model loading, notebook file edits or Jupyter process changes occurred. In an already-running notebook, **refresh alone does not reload changed Python modules**: follow the README reload guidance and recreate the existing dashboard widget to enable synthetic labels and prediction guards.

Source links retained for the report: [GDC clinical dictionary](https://docs.gdc.cancer.gov/Data_Dictionary/viewer/#?view=table-definition-view&id=clinical), [NCI GDC API](https://api.gdc.cancer.gov), [shared identity/time/provenance contract](docs/overview.md#shared-identity-time-revision-and-provenance-contract), and [Delta history/retention documentation](https://docs.delta.io/delta-utility/). These are project references, not a new live acquisition, fresh external-documentation audit or clinical-standard conformance assessment.
