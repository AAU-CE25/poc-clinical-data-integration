# Patient-linked lakehouse architecture

**Chosen design:** three logical layers, Bronze raw -> Silver harmonized -> Gold products.
Arrows show batch data flow, not separate services or a choice of cloud platform.
The full model/asset design remains proposed for review; a separately approved [local pilot](../overview.md#implemented-local-pilot-projection) implements a bounded metadata slice, not production infrastructure.

```mermaid
flowchart TB
    Seed["Observed GDC + TCIA seed<br/>TCGA records + CT references"]
    Assets["Existing SEG/model handoff<br/>Inspected metadata only; binaries unverified"]
    A["Centre A<br/>Simulated exports"]
    B["Centre B<br/>Simulated exports"]
    C["Centre C<br/>Simulated exports"]

    subgraph Lakehouse["Lakehouse - three logical layers"]
        direction TB
        Bronze["Bronze - raw files + manifests<br/>Immutable inputs; declared vs landed assets"]
        Silver["Silver - harmonized metadata<br/>Patient records + annotation/asset revisions<br/>Delta proposed"]
        subgraph Gold["Gold - versioned product tables"]
            Snapshot["Patient snapshot / dashboard bundle<br/>Selected image + shape-asset references"]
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
    Assets -->|"Retain supplied metadata; no assumed binaries"| Bronze
    A --> Bronze
    B --> Bronze
    C --> Bronze

    classDef source fill:#f4f5f7,stroke:#68737d,color:#172b3a
    classDef bronze fill:#f5e3d0,stroke:#8a572a,color:#3c2818
    classDef silver fill:#e8eef3,stroke:#596c7c,color:#172b3a
    classDef gold fill:#fff2bf,stroke:#8a711b,color:#3e330d
    class Seed,Assets,A,B,C source
    class Bronze bronze
    class Silver silver
    class Snapshot,Survival gold
```

**Colors:** gray = source inputs; bronze = raw retention; silver = reusable harmonized data; gold = consumer-ready products, not necessarily aggregates.

## Layers

| Layer | Purpose | Contents |
|---|---|---|
| Bronze | Preserve inputs for audit and replay. | Native GDC files, as-received simulated exports, CT references and supplied asset metadata/native payloads. Retain source/release/checksum evidence and distinguish declared, landed and verified assets. |
| Silver | Harmonize once for reuse by both products. | Shared clinical, biospecimen, molecular and imaging records; annotation/content revisions, segments, exact source-image links, geometry and derived-asset provenance. Structured Delta tables are proposed; binaries stay files. |
| Gold | Publish versioned, consumer-oriented products. | Patient snapshot/dashboard bundles pin compatible clinical/annotation/segment/mesh/mapping/derivation versions, selection, alignment and missingness; separate survival data require agreed origin/event/censoring rules. |

## Why this design

- **Shared identity:** Centres A/B/C simulate exports from the same observed cohort, not independent patients or relabeled TCGA sites. Explicit local-to-canonical ID links reunite their records; keep observed, synthetic and derived provenance distinct. The original archive files remain unchanged.
- **No fourth layer:** parsing, code/unit mapping and validation are processing steps into Silver. Intermediate computation need not become a separately persisted staging layer.
- **Two product shapes:** Gold uses versioned tables, with an optional JSON snapshot export. Keep linked/nested patient details and selected shape references rather than a flat survival row. Bundles are not necessarily contemporaneous patient states; scan-to-clinical alignment can stay null. Survival labels and post-baseline data remain separate from predictors; fitting models is downstream.
- **Existing assets, not generation:** infrastructure targets linking/versioning existing SEG, segments and derived STL/model assets. Reference-only CT studies with no local pixels or shapes remain valid. Native DICOM/SEG, masks and meshes stay in file/object storage, not Delta payloads. Segmentation/conversion algorithms, dashboard/timeline UI, rendering and dynamic anatomy are downstream, not implemented here; not every CT/PET volume must be downloaded to describe an existing asset.
- **Exact provenance and geometry:** a SEG's own series is not its source-image series. Pin source/content revisions and preserve competing annotations, source links, frame/coordinate contracts and declared-versus-verified integrity. Patient identity alone establishes neither spatial nor temporal alignment; see the [imaging model](../data-models/data-model-imaging.md) and [shared contract](../overview.md#shared-identity-time-revision-and-provenance-contract).

## Alternatives and tradeoffs

| Layer design | Benefit | Tradeoff |
|---|---|---|
| Raw -> products only | Fewest layers and schemas. | Each product can duplicate mapping logic; no reusable shared patient model. |
| **Bronze -> Silver -> Gold (chosen)** | One harmonized representation serves both products. | Requires shared schemas, identity rules and validation. |
| Four layers, including persisted parsed staging | Easier independent parser debugging and replay. | More stored copies, schemas and dependencies; add only when justified. |

**Storage is a separate decision.** Delta is proposed for Silver/Gold because it provides consistent per-table commits, versioned updates and SQL/Python access. Immutable plain Parquet is possible, but snapshot selection and updates need custom management. A SQL warehouse or Postgres is viable for small structured datasets, including molecular tables; native files still need separate file storage.

Medallion describes logical data organization; Delta describes table storage; cloud/deployment is another choice. These layers do not require separate physical lakehouses or guarantee atomic publication across tables. A published product must identify compatible input table and domain content revisions. Delta time travel depends on retention and is not durable clinical/asset history.

References: [Databricks medallion pattern](https://learn.microsoft.com/en-us/azure/databricks/lakehouse/medallion), [Fabric medallion guidance](https://learn.microsoft.com/en-us/fabric/onelake/onelake-medallion-lakehouse-architecture).
Repository context: [overview](../overview.md#lakehouse-layers), [source/access limits](../data-sources.md), [identity and simulation](../simulation-and-harmonization.md).

**Status:** the pinned 10-participant GDC sample (40 raw files), 65 CT references and landing/verification tooling remain unchanged. The optional offline Python/Delta prototype now persists TCGA-50-5045 metadata through Bronze, nine Silver projections and one versioned Gold bundle; it is not a general all-domain implementation. The colleague handoff supplies metadata, not SEG/STL binaries; exact source-series resolution and clinical alignment remain open. No cohort change is approved. Simulation, full harmonization/asset ingestion, orchestration and production publication remain future work pending model agreement.
