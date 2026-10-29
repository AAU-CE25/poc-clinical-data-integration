# Simulated clinics and harmonization

Related conceptual models: [Clinical](data-models/data-model-clinical.md), [Biospecimen](data-models/data-model-biospecimen.md), [Molecular](data-models/data-model-molecular.md) and [Imaging](data-models/data-model-imaging.md). The [local pilot](overview.md#implemented-local-pilot-projection) implements bounded one-participant projections; the full models and simulated feeds remain unimplemented.

## Why simulate centers
TCGA/TCIA are curated archives, not ready operational clinic feeds. Simulated source centers remain necessary to test multi-site ingestion, schema variation, and harmonization. Keep `synthetic_clinic_id` distinct from the TCGA tissue source site (TSS) and barcode sequencing/characterization center. Preserve biological values as observed unless they were explicitly synthetically generated; mark observed, synthetic, and derived data distinctly.

Example simulated exports:
- Clinic A: FHIR/mCODE NDJSON + DICOM
- Clinic B: CSV + DICOM + MAF
- Clinic C: XML/JSON + DICOM

Introduce controlled schema, code, unit, date, structure, and missingness differences first; add intentional errors only later. Use codebooks and keep generator settings, seeds, and expected results as a test oracle separate from the pipeline.

## Principles
- TCGA source stays immutable with original IDs and provenance.
- Simulated clinic exports are clearly synthetic: `is_synthetic`, `synthetic_clinic_id`, `source_system`, `batch_id`, and lineage fields.
- Start with controlled, documented differences between clinics (field names, code values with codebooks, units, structure, missingness); inject intentional errors only later.
- Generator settings, seeds and expected results form a test oracle, kept separate from the pipeline.
- Multiple simulated exports of one patient are not independent patients; split ML data by participant.

## Harmonization
Value mapping is driven by explicit versioned mapping tables:

`source_system, source_field, source_value -> canonical_field, canonical_value, mapping_version`

Unmapped values go to a quarantine table; never guess. Use standard vocabularies where possible (ICD-O-3, ICD-10, GDC dictionary). FHIR + mCODE are candidate oncology exchange interfaces; OMOP may serve as an optional analytics projection, not a chosen replacement for the four-domain model. Preserve DICOM study/series/SOP identity and SEG source/segment relationships when linking existing assets. Pixel access, segmentation algorithms and rendering are not implemented. [GA4GH Phenopackets](https://phenopacket-schema.readthedocs.io/) may package phenotype and genomics for future research exchange.

## Temporal and multimodal harmonization
Represent clinical, material/assay and imaging/annotation/segment/asset records around the same canonical participant. Apply the [shared identity/time/revision/provenance contract](overview.md#shared-identity-time-revision-and-provenance-contract): source-scoped patient crosswalks, clinical offsets with origin/precision, separate creation/derivation/ingestion times and immutable interpretations. Unchanged reruns must not invent events; corrections preserve prior revisions, and uncertain correspondence remains unresolved. Retain original codes, units and missingness alongside mappings.

Gold snapshot/dashboard bundles pin compatible clinical and selected annotation/segment/mesh, mapping and derivation revisions with alignment and selection/adjudication rules. They need not be contemporaneous patient states. The handoff's 36 null scan `clinical_day` values stay unknown; neither retrieval/derivation time nor de-identified study dates anchor clinical replay. Multiple annotations/radiologist variants are not new visits or automatic supersessions.

Keep exact source-image links, frame/coordinate/units and transform metadata with content revisions; a SEG series is not its source CT/PET series. Declared metadata paths/hashes are not landed/verified assets. Native SEG/masks and derived meshes remain files; reference-only imaging is valid. Linking/versioning existing assets is in proposed scope, but generation/conversion algorithms, dashboard UI, rendering and dynamic anatomy are downstream. See the [imaging contracts](data-models/data-model-imaging.md#content-geometry-and-publication-contracts).

The colleague's prepared clinical checkpoint remains a distinct source/derivation with incomplete upstream provenance, not a replacement for pinned BCR XML. No cohort expansion is approved; the single overlap TCGA-50-5045 still lacks exact source-series resolution.

For survival research, publish duration plus event/censoring indicator, explicit time origin, and right-censoring semantics—not an ordinary binary label. Keep participant-level splits so samples, aliquots, and other related records cannot cross splits; fit preprocessing only on training data. Record dataset version, feature provenance, mappings, inclusion/exclusion criteria, missingness, label definition, and GDC release. TCGA timelines and follow-up are sparse/obfuscated or incomplete, so results are exploratory and require external validation. Site-held-out evaluation is meaningful only for meaningful real site assignments; synthetic-site performance alone does not demonstrate clinical generalization.

Related shape assets stay in the participant's split; labels and post-baseline data stay separate from baseline predictors. Imaging/dashboard inclusion does not establish model eligibility or supply missing split assignments. The metadata export includes no connected predictions.

## Quality
Delta does not enforce foreign keys and is atomic per table. Before controlled publication, check source-scoped identities, material hierarchy/assay roles, duplicate source keys, exact source links, input revision compatibility, content integrity and geometry contracts as well as domains/completeness. Keep unresolved links and failed verification visible; do not silently substitute sources, select a preferred correction or interpret absent annotations as absent disease. Retain domain history explicitly; Delta time travel depends on log/data retention and is not a replacement for it.
