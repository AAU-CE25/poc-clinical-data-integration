# Data model: Clinical

This proposed logical model separates patient-snapshot facts from derived survival labels; it is not an implemented schema.

```mermaid
erDiagram
    PARTICIPANT ||..o{ DIAGNOSIS : has
    PARTICIPANT ||..o{ SMOKING_EXPOSURE : has
    PARTICIPANT ||..o{ TREATMENT : has
    PARTICIPANT ||..o{ OUTCOME_OBSERVATION : has
    PARTICIPANT ||--o{ SURVIVAL_LABEL : receives

    PARTICIPANT {
        string participant_id PK
        string source_patient_barcode
        string source_patient_uuid
        string gender_source
        int age_at_diagnosis
    }
    DIAGNOSIS {
        string diagnosis_id PK
        string participant_id FK
        string histology
        string anatomic_subdivision
        string pathologic_stage
        string tnm_edition
    }
    SMOKING_EXPOSURE {
        string exposure_id PK
        string participant_id FK
        string smoking_code_source
        decimal pack_years
    }
    TREATMENT {
        string treatment_id PK
        string participant_id FK
        string kind
        string name_source
        int start_offset_days
        int end_offset_days
    }
    OUTCOME_OBSERVATION {
        string outcome_id PK
        string participant_id FK
        string record_context
        string vital_status_source
        int death_offset_days
        int followup_offset_days
    }
    SURVIVAL_LABEL {
        string participant_id PK, FK
        string label_version PK
        string time_origin
        decimal duration_days
        boolean event_observed
        string adjudication_status
    }
```

PK/FK marks logical keys, not enforced Delta constraints; `||` means one and `o{` zero or many.
Dashed links use independent child keys; survival labels use `(participant_id, label_version)`.
Non-key source attributes may be null.

## Source mapping

The [GDC manifest](../../manifests/tcga_lung_multimodal_open.tsv) pins the clinical BCR XML files.
Paths below use local XML names **with parent context**, preserving namespaces during parsing.

| Record | Source mapping |
|---|---|
| Participant | `bcr_patient_barcode`, `bcr_patient_uuid`, `gender`, `age_at_initial_pathologic_diagnosis`; retain the demographic value as reported. |
| Diagnosis | `histological_type`, `anatomic_neoplasm_subdivision`, `stage_event/pathologic_stage`, `stage_event/system_version`; retain clinical/pathologic TNM detail from `stage_event/tnm_categories` when supplied. |
| Smoking exposure | `tobacco_smoking_history` -> source code; `number_pack_years_smoked` -> pack-years. Decode only with a versioned codebook. |
| Treatment | `drugs/drug`: `drug_name`, `days_to_drug_therapy_start`, `days_to_drug_therapy_end`; `radiations/radiation`: `radiation_type`, `days_to_radiation_therapy_start`, `days_to_radiation_therapy_end`. Retain treatment UUID/barcode and reported dose/unit alongside these key fields. |
| Outcome observation | Patient-level or `follow_ups/follow_up`: `vital_status`, `days_to_death`, `days_to_last_followup`, `days_to_last_known_alive`; preserve follow-up UUID/barcode and which field supplied the follow-up offset. |
| Survival label | Derived from reconciled outcome observations, not an XML column; duration, event/censoring indicator and time origin are separate fields. |

## Interpretation

- **Identity:** `PARTICIPANT` is shared by all four domains. Verify barcode/UUID links through cohort metadata; future centre exports need `(source_system, local_patient_id) -> participant_id`, not demographic matching.
- **Source context:** retain original record IDs, file identity and offsets with their source definitions. Missing is not zero, no treatment or alive; offsets are not calendar dates, and sparse nested records are not a complete history.
- **Reconciliation:** top-level and nested follow-ups can conflict. Keep observations separate until adjudicated; XML order and retrieval dates do not decide the latest clinical outcome. Keep stage with its edition rather than silently translating it.
- **Survival:** label derivation and time-origin policy remain unresolved and unimplemented. A confirmed death supports an event; valid alive follow-up may support right censoring. Keep labels and post-baseline observations separate from baseline predictor inputs.

Related: [biospecimen](data-model-biospecimen.md), [molecular](data-model-molecular.md), [imaging](data-model-imaging.md), [source context](../data-sources.md).
