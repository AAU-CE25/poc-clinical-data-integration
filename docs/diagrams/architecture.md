# Patient-linked lakehouse architecture

A logical batch flow from real research data through simulated clinical centers to one coherent representation per patient. Arrows show data flow, not implementation status or a choice of cloud platform.

```mermaid
flowchart TB
    Seed["GDC + TCIA / IDC seed data<br/>TCGA records + matched CT where available"]
    A["Centre A"]
    B["Centre B"]
    C["Centre C"]
    Raw["Raw landing<br/>Unchanged source and export files"]
    Harmonize["Harmonization<br/>Parse / link patient IDs<br/>map codes and units / validate"]
    Tables["Harmonized patient-linked Delta tables"]
    Viewer["Patient snapshot + image references"]
    ML["Survival dataset across participants<br/>Duration + event / censor indicator<br/>Survival ML research"]

    Seed --> A
    Seed --> B
    Seed --> C
    A --> Raw
    B --> Raw
    C --> Raw
    Raw --> Harmonize --> Tables
    Tables --> Viewer
    Tables --> ML

    classDef flow fill:#e8f1fb,stroke:#356a9a,color:#172b3a
    classDef output fill:#e0f2f1,stroke:#28756e,color:#153431
    class Seed,A,B,C,Raw,Harmonize,Tables flow
    class Viewer,ML output
```

| Step | Purpose |
|---|---|
| Seed data | Use observed TCGA biology as the basis, matching CT by participant identifier where available. |
| Simulated Centre A / B / C | Use the same seed cohort, with differences in records, formats or local IDs as examples, not fixed per-centre modality requirements. |
| Raw landing | Retain original archive data and simulated exports unchanged, with checksums and provenance. |
| Harmonization | Parse records, apply explicit local-to-canonical identity links, map codes/units, and quarantine invalid or unmapped values. |
| Patient-linked tables | Link clinical, specimen, assay and imaging metadata while native images remain referenced files, not Delta payloads. |
| Patient snapshot | Publish a consolidated patient record with available diagnosis, stage, demographics, selected molecular summaries, missingness and provenance. |
| Survival research | Publish a versioned dataset across participants with a defined time origin, duration and event/censoring indicator. |

Centre A, Centre B and Centre C are **simulated**, not three independent cohorts or relabeled TCGA source sites. Explicit local-to-canonical identity links consolidate their records for the same patient.

The snapshot links an imaging reference list with collection, patient, study and series IDs, source/retrieval metadata, reference availability, and supported source links. References are distinct from locally downloaded assets; API query URLs are not guaranteed browser-viewer URLs and promise neither preview nor download. A snapshot is an assembled data product, not necessarily a single-timepoint observation or an actual patient image. Retain dates/offsets per observation when known; do not invent patient facts or chronology.

**Status and limits:** currently only the pinned 10-participant cohort, 40 GDC raw files and 65 CT metadata references exist, with local landing/verification tooling. Simulated feeds, harmonization/Delta and the two published outputs are not built. A simple snapshot display may be a downstream demonstration; UI implementation is outside the lakehouse scope. Clinical timeline UI, scan/volume rendering, 3D reconstruction, segmentation, patient-specific anatomy and a dynamic digital twin are out of scope. This output requires neither pixel downloads nor masks. One patient is the presentation unit, not an adequate ML training cohort.

Preserve **observed**, **synthetic** and **derived** provenance, including source IDs and transformation versions; simulated exports do not change underlying observed biology. Native images remain source files referenced by metadata, not implied local assets. Survival data still requires temporal outcome and censoring semantics across participants.

Source of truth: [current artifacts and diagram index](README.md), [layers and standards](../overview.md#lakehouse-layers), [source/access limits](../data-sources.md), [identity and simulation principles](../simulation-and-harmonization.md).
