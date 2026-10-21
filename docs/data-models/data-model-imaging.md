# Data model: Imaging

This proposed logical model links participants to study and series references, not local image assets; it is not an implemented schema.

```mermaid
erDiagram
    PARTICIPANT ||..o{ STUDY_REFERENCE : has
    STUDY_REFERENCE ||..|{ SERIES_REFERENCE : contains

    PARTICIPANT {
        string participant_id PK
        string source_patient_barcode
        string source_patient_uuid
    }
    STUDY_REFERENCE {
        string collection PK
        string study_instance_uid PK
        string participant_id FK
    }
    SERIES_REFERENCE {
        string collection PK, FK
        string series_instance_uid PK
        string study_instance_uid FK
        string modality
        int image_count
        date metadata_retrieved_date
    }
```

PK/FK marks logical keys, not enforced Delta constraints; `||` means one, `o{` zero or many, `|{` one or many.
Dashed links use independent child keys; non-key source attributes may be null.
The study key is `(collection, study_instance_uid)`; the series key is `(collection, series_instance_uid)`.
The series FK is **both** `collection` and `study_instance_uid`, not the study UID alone.

## Source mapping

The [TCIA reference manifest](../../manifests/tcia_tcga_lung_ct_references.tsv) contains 65 CT series across 20 studies for ten participants.
Study references are grouped from those series, not a complete inventory of a participant's imaging.
The table covers all manifest columns; descriptive and provenance attributes accompany series references without a separate registry.

| Record or attributes | Exact manifest columns |
|---|---|
| Participant linkage | `project_id`, `participant_id`; verify the source TCGA barcode through the [cohort](../../cohorts/tcga_lung_multimodal.tsv), which also retains GDC case UUID. |
| Study identity and parent | `collection`, `study_instance_uid`, `participant_id`. |
| Series identity and content | `collection`, `study_instance_uid`, `series_instance_uid`, `modality`, `image_count`. |
| Optional scanner and description | `manufacturer`, `manufacturer_model_name`, `series_description`, `body_part_examined`. |
| Collection, access and attribution | `collection_uri`, `license_name`, `license_uri`, `api_reference`, `metadata_retrieved_date`. |

## Interpretation

- **Identity:** `PARTICIPANT` is the same shared entity as in [clinical](data-model-clinical.md), not another patient table. UIDs are opaque strings; validate unique series keys and consistent participant/study associations before grouping metadata.
- **References only:** image count is reported source metadata, not a verified local file count. No pixels, thumbnails, per-instance metadata or segmentation schema is required. Do not fabricate local paths or preview URLs; collection/API links do not guarantee a browser preview or download.
- **Retrieval context:** retain collection, API and license attribution with each reference. `metadata_retrieved_date` is a metadata-query date, not acquisition time or a clinical timestamp; it cannot establish scan chronology or current access.

Related: [architecture](../diagrams/architecture.md), [source/access context](../data-sources.md).
