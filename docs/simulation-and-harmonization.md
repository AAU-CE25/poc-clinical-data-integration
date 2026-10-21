# Simulated clinics and harmonization

Related conceptual models: [Clinical](data-models/data-model-clinical.md), [Biospecimen](data-models/data-model-biospecimen.md), [Molecular](data-models/data-model-molecular.md) and [Imaging](data-models/data-model-imaging.md). These describe source-linked records and quality rules, not implemented tables or simulated feeds.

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

Unmapped values go to a quarantine table; never guess. Use standard vocabularies where possible (ICD-O-3, ICD-10, GDC dictionary). Use FHIR + mCODE for oncology clinical exchange; OMOP may serve as an optional analytics projection rather than the primary multimodal model. Preserve DICOM identifiers for imaging references; pixel access and segmentation standards are outside this PoC. [GA4GH Phenopackets](https://phenopacket-schema.readthedocs.io/) may package phenotype and genomics for future research exchange.

## Temporal and multimodal harmonization
Represent participant, clinical event, diagnosis, treatment, outcome, specimen, aliquot, assay, genomic variant, gene expression and imaging references as related records. Preserve temporal fields and the source time origin, including GDC `days_to_*` offsets, even though timeline UI is out of scope. Retain original codes and units alongside mapped values. Publish available patient facts and selected molecular summaries with missingness/provenance, not invented chronology. The snapshot is assembled from source observations, not necessarily one clinical timepoint. Imaging references retain source study/series IDs, retrieval metadata and availability; do not confuse references with downloaded pixels or promise previews from API URLs. Segmentation and rendering are not required outputs.

For survival research, publish duration plus event/censoring indicator, explicit time origin, and right-censoring semantics—not an ordinary binary label. Keep participant-level splits so samples, aliquots, and other related records cannot cross splits; fit preprocessing only on training data. Record dataset version, feature provenance, mappings, inclusion/exclusion criteria, missingness, label definition, and GDC release. TCGA timelines and follow-up are sparse/obfuscated or incomplete, so results are exploratory and require external validation. Site-held-out evaluation is meaningful only for meaningful real site assignments; synthetic-site performance alone does not demonstrate clinical generalization.

## Quality
Delta does not enforce foreign keys and is atomic per table, so run quality checks (referential, domain, completeness) and publish datasets in a controlled step.
