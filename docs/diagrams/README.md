# Lakehouse diagrams

These GitHub-rendered Mermaid views describe the research PoC, not a deployed platform.

| View | Purpose |
|---|---|
| [Architecture](architecture.md) | Batch sources and harmonization into patient snapshots with image references and survival research data |

**Implemented:** the pinned five LUAD + five LUSC cohort, 40 checksum-verified GDC files (44,479,254 bytes), 65 CT metadata references, and idempotent download/verification tooling. Local raw data is untracked and obtained per device. **Planned:** simulated feeds, harmonization/Delta and the two data outputs. A simple snapshot display and survival models are downstream demonstrations/research, not implemented. **Out of scope:** timeline UI, scan/3D rendering, segmentation, patient-specific anatomy and dynamic digital twins; no pixel download or mask generation is required.

The [cohort definition](../../cohorts/tcga_lung_multimodal.tsv), [GDC file manifest](../../manifests/tcga_lung_multimodal_open.tsv), [CT references](../../manifests/tcia_tcga_lung_ct_references.tsv), and [sample CLI](../../src/lakehouse_poc/sample_data.py) are the source of truth for the current slice. The [overview](../overview.md), [data-source notes](../data-sources.md), and [harmonization principles](../simulation-and-harmonization.md) explain proposed decisions and limitations. Diagrams are design sketches, not database migrations.

Separate conceptual data models: [Clinical](../data-models/data-model-clinical.md), [Biospecimen](../data-models/data-model-biospecimen.md), [Molecular](../data-models/data-model-molecular.md) and [Imaging](../data-models/data-model-imaging.md). Each explains actual source fields, proposed relationships and missing-data/quality rules.
