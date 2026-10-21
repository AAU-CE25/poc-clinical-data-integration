# Patient-linked lakehouse architecture

**Chosen design:** three logical layers, Bronze raw -> Silver harmonized -> Gold products.
Arrows show batch data flow, not separate services or a choice of cloud platform.

```mermaid
flowchart TB
    Seed["Observed GDC + TCIA seed<br/>TCGA records + CT references"]
    A["Centre A<br/>Simulated exports"]
    B["Centre B<br/>Simulated exports"]
    C["Centre C<br/>Simulated exports"]

    subgraph Lakehouse["Lakehouse - three logical layers"]
        direction TB
        Bronze["Bronze - raw files<br/>Immutable as-received files + CT reference metadata"]
        Silver["Silver - harmonized Delta tables<br/>Shared patient-linked records"]
        subgraph Gold["Gold - versioned product tables"]
            Snapshot["Patient snapshot + image references"]
            Survival["Survival-analysis dataset"]
        end
        Bronze -->|"Parse + harmonize + validate"| Silver
        Silver --> Snapshot
        Silver --> Survival
    end

    Seed --> A
    Seed --> B
    Seed --> C
    Seed -->|"Unchanged archive files + metadata"| Bronze
    A --> Bronze
    B --> Bronze
    C --> Bronze

    classDef source fill:#f4f5f7,stroke:#68737d,color:#172b3a
    classDef bronze fill:#f5e3d0,stroke:#8a572a,color:#3c2818
    classDef silver fill:#e8eef3,stroke:#596c7c,color:#172b3a
    classDef gold fill:#fff2bf,stroke:#8a711b,color:#3e330d
    class Seed,A,B,C source
    class Bronze bronze
    class Silver silver
    class Snapshot,Survival gold
```

**Colors:** gray = source inputs; bronze = raw retention; silver = reusable harmonized data; gold = consumer-ready products, not necessarily aggregates.

## Layers

| Layer | Purpose | Contents |
|---|---|---|
| Bronze | Preserve inputs for audit and replay. | Native GDC files, as-received simulated exports and CT reference metadata, with checksums and source provenance. |
| Silver | Harmonize once for reuse by both products. | Shared patient-linked clinical, biospecimen, molecular and imaging-reference Delta tables; retain source IDs, missingness and known offsets. |
| Gold | Publish versioned, consumer-oriented products. | Patient snapshots with linked image references; a survival-analysis dataset with explicit time origin, duration, event definition and censoring policy. |

## Why this design

- **Shared identity:** Centres A/B/C simulate exports from the same observed cohort, not independent patients or relabeled TCGA sites. Explicit local-to-canonical ID links reunite their records; keep observed, synthetic and derived provenance distinct. The original archive files remain unchanged.
- **No fourth layer:** parsing, code/unit mapping and validation are processing steps into Silver. Intermediate computation need not become a separately persisted staging layer.
- **Two product shapes:** Gold uses versioned tables, with an optional JSON snapshot export. Keep linked or nested patient details and image references rather than forcing a full patient object into a flat survival row. Survival labels require agreed time-origin, event and censoring rules before publication; model fitting is downstream.
- **References, not pixels:** CT references retain collection, patient, study and series IDs plus source/retrieval and license context. They are not verified local assets or guaranteed preview URLs. Native DICOM/SVS/PDF files, if later needed, remain files rather than Delta payloads; this snapshot requires no image ingestion, timeline, rendering, 3D or segmentation.

## Alternatives and tradeoffs

| Layer design | Benefit | Tradeoff |
|---|---|---|
| Raw -> products only | Fewest layers and schemas. | Each product can duplicate mapping logic; no reusable shared patient model. |
| **Bronze -> Silver -> Gold (chosen)** | One harmonized representation serves both products. | Requires shared schemas, identity rules and validation. |
| Four layers, including persisted parsed staging | Easier independent parser debugging and replay. | More stored copies, schemas and dependencies; add only when justified. |

**Storage is a separate decision.** Delta is proposed for Silver/Gold because it provides consistent per-table commits, versioned updates and SQL/Python access. Immutable plain Parquet is possible, but snapshot selection and updates need custom management. A SQL warehouse or Postgres is viable for small structured datasets, including molecular tables; native files still need separate file storage.

Medallion describes logical data organization; Delta describes table storage; cloud/deployment is another choice. These layers do not require separate physical lakehouses or guarantee atomic publication across tables. A published product must identify compatible input table versions.

References: [Databricks medallion pattern](https://learn.microsoft.com/en-us/azure/databricks/lakehouse/medallion), [Fabric medallion guidance](https://learn.microsoft.com/en-us/fabric/onelake/onelake-medallion-lakehouse-architecture).
Repository context: [overview](../overview.md#lakehouse-layers), [source/access limits](../data-sources.md), [identity and simulation](../simulation-and-harmonization.md).

**Status:** only the pinned 10-participant GDC sample (40 raw files), 65 CT metadata references and local landing/verification tooling are implemented; simulation, Delta tables and Gold products remain future work.
