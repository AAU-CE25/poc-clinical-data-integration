# Simulated clinics and harmonization

## Principles
- TCGA source stays immutable with original IDs and provenance.
- Simulated clinic exports are clearly synthetic: `is_synthetic`, `source_system`, `batch_id`, lineage fields.
- Start with controlled, documented differences between clinics (field names, code values with codebooks, units, structure, missingness); inject intentional errors only later.
- Generator settings, seeds and expected results form a test oracle, kept separate from the pipeline.
- Multiple simulated exports of one patient are not independent patients; split ML data by participant.

## Harmonization
Value mapping is driven by explicit versioned mapping tables:

`source_system, source_field, source_value -> canonical_field, canonical_value, mapping_version`

Unmapped values go to a quarantine table; never guess. Use standard vocabularies where possible (ICD-O-3, ICD-10, GDC dictionary, OMOP).

## Quality
Delta does not enforce foreign keys and is atomic per table, so run quality checks (referential, domain, completeness) and publish datasets in a controlled step.
