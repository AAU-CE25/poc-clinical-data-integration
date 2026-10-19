# Overview

## Goal and scope
This repository builds the batch lakehouse and data harmonization foundation for pan-cancer research, starting with TCGA-LUAD (585 GDC cases) and TCGA-LUSC (504; counts verified in Oct 2026). TCGA and TCIA are curated archives, not operational multi-site clinic feeds, so simulated clinic centers remain necessary to exercise source integration.

The downstream goals are (1) a multimodal patient representation suitable for 2D/3D cancer visualization and (2) ML research such as survival prediction, risk stratification, outcome prediction, and subtype/response exploration. These are research prototypes, not clinically validated products. With TCGA/TCIA, call the result a **multimodal patient representation**, not a full digital twin: TCGA follow-up is sparse/partial, whereas a true twin implies longitudinal updates and simulation. Controlled-access data is out of scope.

## Architecture and stack rationale
- **Lake** (OneLake/object storage): keeps immutable native files and accommodates structured, semi-structured, binary scientific/imaging, and unstructured data.
- **Warehouse**: enforced schemas/constraints, but poor for raw files and large assay data.
- **Lakehouse (Delta)**: Delta tables over lake storage provide schema, versioning/time travel, and SQL for structured data. Not every artifact belongs in Delta: retain native DICOM, SVS, PDF, BAM, and raw source files in object storage; put extracted metadata, mappings, clinical/molecular tables, lineage, quality results, and derived features in Delta. Delta is not Postgres: no enforced foreign keys and atomicity is per table, so quality checks and controlled publication are required. See [Fabric medallion architecture](https://learn.microsoft.com/fabric/onelake/onelake-medallion-lakehouse-architecture).
- **Batch ingestion**: GDC releases and clinic exports arrive as files; streaming adds nothing.
- Proposed stack: PySpark/Python + SQL transforms; orchestrator = Fabric Data Factory pipelines (or Dagster without Fabric); consumption via Power BI / SQL / Python.

## Architecture at a glance

```mermaid
flowchart LR
    subgraph Sources["Batch sources"]
        GDC["GDC<br/>Clinical / biospecimen<br/>Genomics / pathology"]
        TCIA["TCIA / IDC<br/>Radiology: DICOM"]
        A["Clinic A<br/>FHIR / mCODE NDJSON + DICOM"]
        B["Clinic B<br/>CSV + DICOM + MAF"]
        C["Clinic C<br/>XML / JSON + DICOM"]
    end

    subgraph Control["Ingestion and control plane"]
        M["Batch manifest<br/>checksums / source + batch IDs<br/>access / license / provenance"]
        V["Validation<br/>quality checks / quarantine"]
    end

    subgraph Lake["Lake storage"]
        Bronze["Bronze: immutable native objects<br/>XML / JSON / CSV / MAF / TSV<br/>DICOM / SVS / PDF / BAM"]
    end

    subgraph Delta["Delta tables"]
        Stage["Source-normalized staging<br/>per-source adapters<br/>DICOM metadata extraction"]
        Silver["Silver: harmonized model<br/>participant / clinical events<br/>specimens / assays / genomics<br/>imaging / segmentation metadata<br/>mappings / quality / lineage"]
        GoldV["Gold: viewer products<br/>patient snapshot + timeline<br/>imaging / segmentation manifest"]
        GoldM["Gold: ML products<br/>analysis-ready datasets<br/>survival analysis dataset"]
        OMOP["Optional OMOP analytics projection"]
    end

    subgraph Consumers["Downstream consumers"]
        Viewer["2D / 3D viewer<br/>DICOMweb / object references<br/>Does not query raw files or tables"]
        ML["ML experimentation<br/>and evaluation"]
        Exchange["Research exchange<br/>GA4GH Phenopackets"]
    end

    GDC --> M
    TCIA --> M
    A --> M
    B --> M
    C --> M
    M --> V
    V -->|"accepted + traceable"| Bronze
    V -->|"unmapped / invalid"| Q["Quarantine"]
    Bronze --> Stage
    Stage --> Silver
    Silver --> GoldV
    Silver --> GoldM
    Silver -.-> OMOP
    Silver -.-> Exchange
    GoldV --> Viewer
    GoldM --> ML
    Bronze -. "native imaging objects" .-> Viewer

    classDef source fill:#e8f1fb,stroke:#356a9a,color:#172b3a
    classDef control fill:#fff3d6,stroke:#9a6b00,color:#332600
    classDef native fill:#e8f5e9,stroke:#39734a,color:#183321
    classDef delta fill:#eee8fa,stroke:#67509a,color:#241b38
    classDef product fill:#e0f2f1,stroke:#28756e,color:#153431
    classDef consumer fill:#fce8e6,stroke:#a0443d,color:#3c1c1a
    class GDC,TCIA,A,B,C source
    class M,V,Q control
    class Bronze native
    class Stage,Silver,OMOP,Exchange delta
    class GoldV,GoldM product
    class Viewer,ML consumer
```

The control plane records what arrived and under which source, batch, access, and license context; validation routes accepted inputs to immutable Bronze storage and invalid or unmapped records to quarantine. Adapters parse source formats and extract DICOM metadata before harmonization into Silver and publication of versioned Gold products. Preserve whether each value is **observed**, **synthetic** (explicitly generated clinic data), or **derived** (for example, a segmentation or feature), with provenance. The viewer receives published manifests, object references, and derived measurements—not direct queries over raw files or tables.

## Lakehouse layers
1. **Bronze / raw landing** — immutable native objects, manifests, checksums, licenses/access class, source and batch IDs (`data/raw/gdc/<project>/<data_type>/<file_id>/<file_name>`, receipts).
2. **Source-normalized / staging** — parsers and schemas per source; extract DICOM tags; retain original codes, units, and IDs.
3. **Silver / harmonized** — canonical participant, clinical event, diagnosis, treatment, outcome, specimen, aliquot, assay, genomic variant, gene expression, imaging study/series/instance, segmentation, terminology mapping, source record, and data quality result entities. Events support temporal fields, including GDC `days_to_*` offsets.
4. **Gold / published products** — versioned patient snapshot/timeline, molecular features, imaging/segmentation manifest, and analysis-ready survival dataset. The viewer consumes manifests/URLs and derived measurements rather than directly joining raw tables.

Native DICOM/SVS/PDF/BAM and source files remain in object storage; Delta holds structured/extracted records and derived data, not binary payloads.

## Initial canonical model (sketch)
Model participant -> specimen/sample -> aliquot -> assay, and link clinical events and imaging studies/series/instances without flattening away their relationships. Core entities are listed in the Silver layer above. Every event should retain a time origin and source temporal values, including GDC `days_to_*` offsets. Lineage includes `source_system`, `source_file_id`, `batch_id`, `is_synthetic`, `mapping_version`, and `ingested_at`; preserve observed values separately from synthetic or derived values.

## Standards and interfaces
- [FHIR](https://hl7.org/fhir/) + [mCODE](https://mcodeinitiative.org/) for oncology clinical exchange.
- [DICOM](https://www.dicomstandard.org/) / [DICOMweb](https://www.dicomstandard.org/using/dicomweb) for imaging; [DICOM SEG](https://www.dicomstandard.org/standards) is preferred for interoperable segmentations.
- [OMOP CDM](https://ohdsi.github.io/CommonDataModel/) is an optional analytics projection, not necessarily the primary multimodal canonical model.
- [GA4GH Phenopackets](https://phenopacket-schema.readthedocs.io/) may be useful as a research exchange package joining phenotype and genomics.

## Downstream ML requirements and limits
Survival analysis needs a duration, event/censoring indicator, explicit time origin, and right-censoring treatment; it is not ordinary binary classification. Split by participant (never sample/aliquot), keep related records in one split, and fit preprocessing on training data only. Record dataset version, feature provenance, mappings, inclusion/exclusion criteria, missingness, label definition, and GDC release. TCGA has sparse/obfuscated timelines and incomplete treatment/follow-up, limiting causal and clinical conclusions; external validation is required. Site-held-out evaluation is useful only when site assignments are meaningful; synthetic-site performance does not establish real clinical generalization.

## Open questions for the ML / digital-twin team
- Which survival time origin and event definition are scientifically appropriate, and what follow-up threshold is acceptable?
- Which modalities and derived measurements are needed for a useful 2D/3D representation? What segmentation coverage is required?
- Which variables are mandatory, what missingness is tolerable, and what external validation cohort is feasible?
- What versioning/reproducibility and refresh cadence are needed as GDC/TCIA collections change?
- Which exchange/output formats and vocabularies are preferred?

## Roadmap
1. **Phase 1 foundation**: reproducible GDC manifests and checksum-verified raw landing — implemented; the matched multimodal cohort is the canonical sample.
2. **Matched multimodal cohort**: select five LUAD and five LUSC participants present in TCIA CT metadata and GDC with open clinical, biospecimen, STAR counts, and masked mutation. The current definition and GDC manifests are in `cohorts/tcga_lung_multimodal.tsv` and `manifests/tcga_lung_multimodal_open.tsv`. GDC files are landed; TCIA DICOM is referenced only, not downloaded.
3. **Next visualization milestone**: extract DICOM metadata; join participant -> specimen -> assay -> imaging; publish a patient-level viewer manifest; then add verified or derived segmentation.
4. **Parallel/next ML milestone**: define the survival task/label; build a participant-level analysis dataset, baseline survival model, and reproducibility/leakage checks. Model implementation remains downstream of this repository's current scope.
5. **Later**: introduce simulated clinics with controlled differences first, then intentional errors; build Delta layers/orchestration and quality gates; publish versioned products.
