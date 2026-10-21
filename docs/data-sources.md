# Data sources

See the [architecture diagram](diagrams/architecture.md) for the logical flow. Domain source mappings and proposed records are documented in [Clinical](data-models/data-model-clinical.md), [Biospecimen](data-models/data-model-biospecimen.md), [Molecular](data-models/data-model-molecular.md) and [Imaging](data-models/data-model-imaging.md).

Source: GDC API `https://api.gdc.cancer.gov` (`/files`, `/cases`, `/data/{file_id}`, `/status` for the data release).

## Data forms and storage
| Form | Examples | Handling |
|---|---|---|
| Structured | Indexed GDC clinical/biospecimen API JSON or tabular records; MAF and TSV molecular outputs | Parse/normalize into tables, retaining source identifiers and provenance |
| Semi-structured | TCGA clinical/biospecimen XML, manifests, FHIR JSON/NDJSON, hierarchical metadata | Preserve raw source; parse into source-normalized records and linked tables |
| Binary scientific/imaging | DICOM CT/PET/NM, SVS whole-slide images, BAM/raw sequencing | Keep native payloads in object storage; store extracted metadata and derived features separately |
| Unstructured | Pathology PDFs, free-text notes | Keep source documents in object storage; add extracted/curated information with provenance |

Not every object belongs in Delta. Store native DICOM/SVS/PDF/BAM and immutable source files in object storage. Delta is for extracted metadata, clinical/molecular tables, mappings, lineage, quality results, and derived features.

## Open-access types used
| Data type | Format | Notes |
|---|---|---|
| Clinical Supplement | BCR XML | one `*_clinical.TCGA-*.xml` per patient (OMF/SSF XML and biotab variants also exist) |
| Biospecimen Supplement | BCR XML | `*_biospecimen.TCGA-*.xml`; patient -> sample -> portion -> analyte -> aliquot |
| Masked Somatic Mutation | MAF (.maf.gz) | 140 columns, GRCh38, keyed by Tumor_Sample_Barcode/aliquot; a file may cover several cases |
| Gene Expression Quantification | STAR augmented counts TSV | GENCODE v36, ~4 MB each; no patient IDs inside, link via GDC file->case/aliquot metadata |

Later candidates: copy number, methylation, miRNA, protein, slide images (SVS, large), pathology report PDFs.

## Radiology and cohort selection
GDC contains clinical/genomic data and digitized pathology; radiology is available through [TCIA](https://www.cancerimagingarchive.net/) / [IDC](https://imagingdatacommons.github.io/) and can be linked through matched TCGA patient identifiers. The [TCIA TCGA-LUAD collection](https://www.cancerimagingarchive.net/collection/tcga-luad/) lists 69 participants and [TCGA-LUSC](https://www.cancerimagingarchive.net/collection/tcga-lusc/) lists 37 (CT/PT/PET/NM depending on collection). These counts and collection versions must be rechecked when generating manifests.

A snapshot cohort with image references is selected from the GDC–TCIA/IDC patient-ID intersection. TCIA collections describe heterogeneous scanners, manufacturers, and protocols, with largely routine-care imaging. This PoC publishes references, not scan rendering or segmentations; pixel downloads and masks are not required. Imaging reference metadata should preserve collection/patient/study/series IDs, source/retrieval information and availability, separately from locally downloaded assets. An API query/source link is not a guaranteed browser-viewer URL, preview or download.

### Current matched multimodal sample
Generated on **2026-10-19** from the public TCIA NBIA Search REST API v1 (`getSeries`, collection `TCGA-LUAD`/`TCGA-LUSC`, modality CT) and GDC API (`/cases`, `/files`, `/status`; Data Release 46.0, August 10, 2026). The NBIA CT query returned 67 LUAD and 37 LUSC unique patients with at least one CT series (collection landing-page participant counts may differ). The selector first requires a TCIA CT series and an exact GDC participant/project match with open BCR XML Clinical Supplement, open BCR XML Biospecimen Supplement, open Gene Expression Quantification using `STAR - Counts`, and open Masked Somatic Mutation. It prefers records with `vital_status` and the matching `days_to_death` (deceased) or `days_to_last_follow_up` (alive) field; it then takes the first five in lexicographic participant-barcode order. All ten selected participants have a complete endpoint, so no survival relaxation was needed. No numeric survival values are copied into the cohort definition.

| Project | Selected participants (lexicographic after eligibility filter) | CT studies | CT series |
|---|---|---:|---:|
| TCGA-LUAD | TCGA-38-4628, TCGA-38-4629, TCGA-50-5044, TCGA-50-5045, TCGA-50-5051 | 10 | 25 |
| TCGA-LUSC | TCGA-34-5231, TCGA-34-5232, TCGA-34-5234, TCGA-34-5236, TCGA-34-5239 | 10 | 40 |

The full cohort definition (`cohorts/tcga_lung_multimodal.tsv`) records GDC case UUID, survival endpoint availability (not endpoint values), API/collection/version/date, representative CT UIDs, and `observed` status. `manifests/tcia_tcga_lung_ct_references.tsv` records each of the 65 CT series with patient/study/series IDs, modality, per-series image count, collection/license reference, and API query reference. These are metadata references only: no CT/DICOM files were downloaded.

| Open GDC data type | LUAD files | LUSC files |
|---|---:|---:|
| Clinical Supplement (BCR XML) | 5 | 5 |
| Biospecimen Supplement (BCR XML) | 5 | 5 |
| Gene Expression Quantification (`STAR - Counts`) | 5 | 5 |
| Masked Somatic Mutation | 5 | 5 |

The canonical GDC manifest `manifests/tcga_lung_multimodal_open.tsv` lists 40 files (44,479,254 bytes); all were landed unchanged and MD5-verified under `data/raw/gdc/`. The receipt is `data/raw/gdc/_receipts/tcga_lung_multimodal.jsonl`.

For routine setup on another device, run **`gdc-sample-data`** from the repository root: it validates the existing metadata and downloads/verifies the pinned GDC files without reselecting patients. `--verify-only` performs offline verification without downloads or receipt writes.

For an explicit maintainer refresh only, run `gdc-cohort`, then `gdc-manifest --cohort cohorts/tcga_lung_multimodal.tsv`, then `gdc-sample-data`. Selection is deterministic for the same API records/release and criteria version; collection membership, metadata, and GDC releases can change, so retain the recorded retrieval date and release and review changed metadata before publishing.

Related references: [GDC clinical data](https://docs.gdc.cancer.gov/Data_Dictionary/viewer/#?view=table-definition-view&id=clinical), [biospecimen data](https://docs.gdc.cancer.gov/Data_Dictionary/viewer/#?view=table-definition-view&id=biospecimen), and [TCGA barcode](https://docs.gdc.cancer.gov/Encyclopedia/pages/TCGA_Barcode/).

## Controlled (out of scope)
BAM/raw sequencing, unmasked/raw variants, germline, fusions, splice junctions — controlled data require dbGaP authorization. Even where controlled BAM is mentioned as a data form, it is not part of this open-access PoC.

## TCGA barcode
`TCGA-38-4631-01A-01D-1753-08`

| Part | Value | Meaning |
|---|---|---|
| Project | TCGA | |
| TSS | 38 | tissue source site = **collection site** |
| Participant | 4631 | |
| Sample type + vial | 01A | 01 = Primary Tumor, 11 = Solid Tissue Normal; A = vial |
| Portion + analyte | 01D | portion 01, analyte D (DNA) |
| Plate | 1753 | |
| Center | 08 | **sequencing/characterization center** |

Neither TSS nor center may be relabeled as a simulated clinic. Keep `synthetic_clinic_id` in a separate namespace from both. Parser: `lakehouse_poc.barcode`.

## Manifest
The default `gdc-manifest` command reads `cohorts/tcga_lung_multimodal.tsv` and writes `manifests/tcga_lung_multimodal_open.tsv`, also the default input to `gdc-land`. Rows are deterministically sorted. Multi-valued fields (cases/samples/aliquots of a multi-case MAF) are `;`-joined and sorted. Case and sample fields are restricted to cohort cases; associated aliquot IDs reflect the file metadata. Gene expression is limited to workflow `STAR - Counts`.
