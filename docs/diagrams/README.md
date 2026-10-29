# Lakehouse diagrams

These GitHub-rendered Mermaid views describe the research PoC, not a deployed platform.

| View | Purpose |
|---|---|
| [Architecture](architecture.md) | Three logical layers publishing patient snapshot/dashboard bundles with selected image/shape references, and separate survival research data |

**Implemented:** the pinned five LUAD + five LUSC cohort, 40 checksum-verified GDC files (44,479,254 bytes), 65 CT references and idempotent landing tooling, plus a separately approved [local Python/Delta pilot](../overview.md#implemented-local-pilot-projection) for TCGA-50-5045's clinical/shape metadata and a pinned Gold bundle. Local data is ignored and device-specific. **Still proposed:** the full four-domain schema, simulation, broader harmonization/orchestration and production products. Native assets remain files; the colleague ZIP is metadata only, not binary verification. **Downstream, not implemented:** segmentation/conversion algorithms, dashboard/timeline UI, scan/3D rendering, survival models and dynamic time-aligned anatomy. Reference-only imaging and unknown clinical alignment remain valid; no blanket pixel download is required.

The [cohort definition](../../cohorts/tcga_lung_multimodal.tsv), [GDC file manifest](../../manifests/tcga_lung_multimodal_open.tsv), [CT references](../../manifests/tcia_tcga_lung_ct_references.tsv), and [sample CLI](../../src/lakehouse_poc/extractors/sample_data.py) are the source of truth for the current slice. The [overview](../overview.md), [data-source notes](../data-sources.md), and [harmonization principles](../simulation-and-harmonization.md) explain proposed decisions and limitations. Diagrams are design sketches, not database migrations.

Separate conceptual data models: [Clinical](../data-models/data-model-clinical.md), [Biospecimen](../data-models/data-model-biospecimen.md), [Molecular](../data-models/data-model-molecular.md) and [Imaging](../data-models/data-model-imaging.md). Each explains actual source fields, proposed relationships and missing-data/quality rules, with a [shared identity/time/revision/provenance contract](../overview.md#shared-identity-time-revision-and-provenance-contract). Final all-domain model approval and broader physical implementation remain pending; the local prototype is a limited projection, not a finalized schema.
