# Data model: Biospecimen

This proposed logical model preserves the material hierarchy behind molecular assays; it is not an implemented schema.

```mermaid
erDiagram
    PARTICIPANT ||..o{ SAMPLE : provides
    SAMPLE ||..o{ PORTION : contains
    PORTION ||..o{ ANALYTE : yields
    ANALYTE ||..o{ ALIQUOT : yields

    PARTICIPANT {
        string participant_id PK
        string source_patient_barcode
        string source_patient_uuid
    }
    SAMPLE {
        string sample_id PK
        string participant_id FK
        string source_uuid
        string source_barcode
        string sample_type_code
        string sample_type_source
    }
    PORTION {
        string portion_id PK
        string sample_id FK
        string source_uuid
        string source_barcode
        string portion_number
    }
    ANALYTE {
        string analyte_id PK
        string portion_id FK
        string source_uuid
        string source_barcode
        string analyte_type_code
        string analyte_type_source
    }
    ALIQUOT {
        string aliquot_id PK
        string analyte_id FK
        string source_uuid
        string source_barcode
    }
```

Each child has exactly one parent; a parent may have zero or many children in the available data.
PK/FK marks logical keys, not enforced Delta constraints; dashed links use independent child keys.
Non-key source attributes may be null.
The [shared identity/time/revision/provenance contract](../overview.md#shared-identity-time-revision-and-provenance-contract) applies; the material hierarchy and source mappings below are unchanged.

## Source mapping

The [GDC manifest](../../manifests/tcga_lung_multimodal_open.tsv) pins the biospecimen BCR XML files.
Map local XML tag names within their recorded hierarchy, not by barcode prefix alone.

| Record | Source mapping |
|---|---|
| Participant | `bcr_patient_barcode`, `bcr_patient_uuid` -> shared participant identity, verified against cohort/GDC metadata. |
| Sample | `bcr_sample_uuid`, `bcr_sample_barcode`, `sample_type_id`, `sample_type`; retain `days_to_collection` and `is_ffpe` when supplied. |
| Portion | `bcr_portion_uuid`, `bcr_portion_barcode`, `portion_number`; optional `weight` retains its source definition. |
| Analyte | `bcr_analyte_uuid`, `bcr_analyte_barcode`, `analyte_type_id`, `analyte_type`; optional `concentration` and `a260_a280_ratio` remain source measurements. |
| Aliquot | `bcr_aliquot_uuid`, `bcr_aliquot_barcode`; retain `plate_id`, `center_id`, `quantity` and `volume` alongside the key fields. |

## Interpretation

- **Shared entities:** `PARTICIPANT` is the same entity as in [clinical](data-model-clinical.md); `ALIQUOT` is the same entity referenced by [molecular assay inputs](data-model-molecular.md), not a second table. Source UUIDs are candidate keys only after uniqueness checks; retain UUIDs and barcodes even when using canonical IDs.
- **Material identity:** preserve tumour versus normal samples (`01` primary tumour, `11` solid tissue normal) and analyte types. Verify XML parentage and GDC associations; independently sorted semicolon-separated manifest identifiers must never be paired positionally.
- **Timing and measurements:** multiple samples, portions or aliquots do not imply different collection timepoints. Keep missing offsets and measurements unknown; do not infer collection dates from shipment dates or invent weight, concentration, quantity or volume units.
- **Centre identity:** tissue source site and sequencing-centre barcode components are not simulated clinics. Future centre exports use the shared participant crosswalk, preserving source file and record identity.

Related: [barcode and source context](../data-sources.md#tcga-barcode).
