# Data model: Imaging

This **proposed logical model for review** extends study/series references to existing patient-specific segmentation and model assets for a downstream 3D dashboard. It is not a final physical schema; a separately approved [local pilot](../overview.md#implemented-local-pilot-projection) implements only bounded projections for TCGA-50-5045, not every box/contract. The diagram focuses on the handoff's DICOM SEG objects; other native mask formats retain their source identity/provenance without fabricated DICOM UIDs. Reference-only imaging remains valid without local pixels, SEG or meshes.

```mermaid
erDiagram
    PARTICIPANT ||..o{ STUDY_REFERENCE : has
    STUDY_REFERENCE ||..|{ SERIES_REFERENCE : contains
    SERIES_REFERENCE ||..o{ ANNOTATION : owns_SEG
    ANNOTATION ||..|{ ANNOTATION_VERSION : has
    ANNOTATION_VERSION ||--|{ SEGMENT : describes
    ANNOTATION_VERSION ||..o{ SOURCE_IMAGE_REFERENCE : cites
    SERIES_REFERENCE |o..o{ SOURCE_IMAGE_REFERENCE : resolves
    SEGMENT ||--o{ ASSET_INPUT : contributes
    MODEL_ASSET_VERSION ||--|{ ASSET_INPUT : derives_from

    PARTICIPANT {
        string participant_id PK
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
    }
    ANNOTATION {
        string annotation_id PK
        string collection FK
        string seg_series_uid FK
        string sop_instance_uid
    }
    ANNOTATION_VERSION {
        string annotation_version_id PK
        string annotation_id FK
        string native_format
        string native_uri
        string source_release
        string source_object_version_uuid
        string declared_sha256
        string availability_status
        string integrity_status
    }
    SEGMENT {
        string annotation_version_id PK, FK
        int segment_number PK
        string label_source
        string role_source
        string algorithm_type
    }
    SOURCE_IMAGE_REFERENCE {
        string source_reference_id PK
        string annotation_version_id FK
        string source_namespace
        string referenced_series_uid
        string referenced_sop_uid
        string referenced_frames
        string resolved_collection FK
        string resolved_series_uid FK
    }
    MODEL_ASSET_VERSION {
        string asset_version_id PK
        string asset_id
        string format
        string object_uri
        string declared_sha256
        string availability_status
        string integrity_status
    }
    ASSET_INPUT {
        string asset_version_id PK, FK
        string annotation_version_id PK, FK
        int segment_number PK, FK
    }
```

PK/FK marks logical keys, not enforced Delta constraints; `||` means one, `|o` zero or one, `o{` zero or many, `|{` one or many. Multiple PK fields form a compound key. Dashed links use independent child keys. Optional source attributes remain null when unknown; common history/provenance fields are described in the [shared contract](../overview.md#shared-identity-time-revision-and-provenance-contract), not repeated in each box.

## Keys and relationships

- **Shared participant:** `PARTICIPANT` is the same entity as in [clinical](data-model-clinical.md). Resolve `(source/collection namespace, local PatientID)` to `participant_id` with retained TCGA barcode/GDC case evidence and mapping version. The dashboard's `(cohort_id, patient_id)` is a source contract, not a globally unique person key; cohort membership is not biological identity.
- **Study and series:** keep keys `(collection, study_instance_uid)` and `(collection, series_instance_uid)`. The series parent FK includes both `collection` and `study_instance_uid`. Here `collection` identifies a source-scoped collection; retain the raw collection name alongside `source_system`, and do not merge same-named collections across archives without equivalence evidence. An annotation's `(collection, seg_series_uid)` references its **SEG series**, not a source CT/PET series. `(collection, sop_instance_uid)` is its source object identity; `annotation_id` is the canonical stable identity.
- **Exact source references:** each annotation version can cite multiple source series, instances and frames. Retain the source namespace and supplied UIDs/frame numbers even when metadata cannot resolve them. `referenced_sop_uid` and frames are null if not supplied; no placeholder instance is invented. Retain source-instance release/object-version/checksum evidence when supplied; UID-only references do not pin pixel content. Optional `(resolved_collection, resolved_series_uid)` links to a known series as a pair, or both remain null. Resolution must match the supplied UID and identity evidence, never another convenient CT series. Zero links means missing reference evidence, not proof that the annotation has no source.
- **Versions and segments:** `annotation_version_id` identifies an immutable native-content/metadata revision under the stable annotation. DICOM UIDs alone are not content versions. Accepted SEG versions have one or more segments, keyed by `(annotation_version_id, segment_number)`; source `SegmentNumber` is local to the owning SEG instance. Keep the original SEG and any supplied native masks as file payloads, not table blobs; non-DICOM payloads must not be assigned fabricated DICOM UIDs.
- **Derived assets:** `asset_id` is a stable derived-output identity; `asset_version_id` pins one immutable output revision. `ASSET_INPUT` links that revision to one or more exact segment revisions; its segment FK includes **both** `annotation_version_id` and `segment_number`. A segment can feed zero or many assets. This supports separate or combined meshes, not one file per tumour or one mesh per patient. Unknown input associations stay unresolved and cannot be published as a fully traced asset.
- **Alternative annotations:** different AI/radiologist objects remain separate annotation identities unless explicit reconciliation evidence says otherwise. Retain algorithm name/version/type, creator and known creation/correction times. A changed interpretation of the same object is a preserved revision, not an overwritten row. Neither DICOM UID suffixes nor filenames establish order, supersession, lesion correspondence or which variant is best.

## Source mapping: current CT references

The [TCIA reference manifest](../../manifests/tcia_tcga_lung_ct_references.tsv) contains 65 CT series across 20 studies for ten participants.
Study references are grouped from those series, not a complete inventory of a participant's imaging.
The table covers all manifest columns; descriptive/provenance attributes accompany references without a generic asset registry.

| Record or attributes | Exact manifest columns |
|---|---|
| Participant linkage | `project_id`, `participant_id`; verify the source TCGA barcode through the [cohort](../../cohorts/tcga_lung_multimodal.tsv), which also retains GDC case UUID. |
| Study identity and parent | `collection`, `study_instance_uid`, `participant_id`. |
| Series identity and content | `collection`, `study_instance_uid`, `series_instance_uid`, `modality`, `image_count`. |
| Optional scanner and description | `manufacturer`, `manufacturer_model_name`, `series_description`, `body_part_examined`. |
| Collection, access and attribution | `collection_uri`, `license_name`, `license_uri`, `api_reference`, `metadata_retrieved_date`. |

`image_count` is reported metadata, not a verified local file count. `metadata_retrieved_date` is the metadata-query date, not acquisition time or a clinical timestamp; it establishes neither scan chronology nor current access. Do not fabricate local paths, instance records or preview URLs from these references.

## Source mapping: colleague metadata handoff

The entries below are in the external metadata-only `VHT_Data_Metadata_Export_9252.zip`, **not repository paths or available binary assets**. The [dated report evidence](../../PROJECT_CONSIDERATIONS.md#colleague-metadata-handoff-reviewed-2026-10-29) records its hash, counts and limitations. Internal IDs above are proposed canonical keys, not source columns.

| Record / contract | Handoff evidence and mapping |
|---|---|
| Participant, study, SEG series and object | `cohorts.json`, `imaging_metadata.csv`, `SOURCE_INVENTORY.json` and `imaging_manifest.json` retain source patient/study/series/SOP identifiers. Manifest `schema_version=1` property `studies` has **annotation-object grain**, not distinct-study grain; group by source patient/study identity separately. |
| Native content and exact source links | `SOURCE_INVENTORY.json`, `imaging_metadata.csv` and manifest source metadata supply source SHA256 strings and series/SEG identifiers. Parse exported `referenced_series_uids` as a list/serialized list and map each member to an individual `SOURCE_IMAGE_REFERENCE.referenced_series_uid` row for the annotation revision. Source instance/frame references remain unknown unless explicitly supplied. Inventory paths do not establish IDC release/object-version UUIDs. |
| Segment | `segment_metadata.csv` uses source-scoped `seg_sop_uid` plus `number` -> canonical `segment_number`; map this to the owning annotation revision and retain reported label, role and algorithm. Manifest preparation `segments` preserves the segment context; do not generate lesion IDs from labels. |
| Mesh output / derivation | Manifest mesh references and recorded mesh hashes describe STL outputs. Retain `preparation_fingerprint`, `mesh_method`, `ignored_labels` and exact input segment revisions. Converter/dependency versions and creation/correction chronology are absent, not recoverable from the fingerprint. |
| Geometry | `frame_of_reference_uid`; preparation `grid_shape`, `spacing_mm`, `slice_spacing_source`, `origin_lps_mm`, `index_to_lps_matrix`; retain the array/index axis convention with these values. |
| Time / availability | All 36 `clinical_day` values are null; `date_note` says de-identified dates are not aligned to clinical replay. `study_date` is not a verified calendar anchor. Runtime paths/hashes are declarations; no DICOM or STL binaries are in the ZIP. |

The handoff describes 36 SEG annotation objects, 28 studies, 22 LUAD patients and 70 segments (36 lung, 19 FDG-avid tumour, 15 nodule); these are not 70 lesions or scans. It has 33 automatic and three semiautomatic, radiologist-corrected objects. Preserve competing variants, including radiologists 1/2, without automatic preference.

Only **TCGA-50-5045** overlaps the pinned ten-participant cohort: the approved local metadata pilot with lung/tumour segments, not a cohort expansion. Its study UID matches the CT manifest but its referenced source-series UID is absent there; exact source-series resolution and modality remain unknown. Molecular/biospecimen coverage for the other 21 imaging patients has not been established.

## Content, geometry and publication contracts

| Contract | Required distinction / retained metadata |
|---|---|
| Content identity | Separate DICOM study/series/SOP identity, source archive release and authoritative object-version UUID, canonical immutable revision ID and checksum algorithm/value. IDC can change bytes without changing DICOM UIDs. Unknown release/UUID stays null; UUID-looking paths are not authoritative IDs. |
| Availability and integrity | Track availability separately as `reference_only`, `declared` or `landed`, and integrity as `not_checked`, `verified` or `failed`, with check evidence/time and verified hash distinct from declared hash. A manifest hash matching an inventory string is not binary verification. A URI is not proof of access; failed checks prevent publication as verified. |
| Native and derived files | Keep original SEG/mask and derived STL/model payloads in file/object storage, retaining format, URI, source/content revision and licenses/access class. The local pilot persists bounded Delta metadata projections only; its referenced binaries remain absent/unverified. STL alone establishes neither units nor frame. |
| Spatial contract | Retain FrameOfReferenceUID, grid shape, spacing, origin and `index_to_lps_matrix`, with explicit matrix-input index-axis order, array storage-axis order and their correspondence, plus LPS/mm convention. Unknown axis conventions remain unresolved, not guessed from matrix dimensions. Derived assets retain coordinate system, units, frame, transform direction/matrix and any registration provenance. Do not assume equal source/SEG grids or registered CT/PET because a patient matches. |
| Documented conversion | Handoff preparation says `marching_cubes level 0.5, zero-padded, unsmoothed`; slice spacing is 1-10 mm. Its README says the viewer converts **all surfaces together** LPS -> RAS. Code/rendering is unverified; missing axis/code/dependency details need confirmation, and resolution is not diagnostic geometric accuracy. Regenerated bytes may differ across dependencies. |
| Gold snapshot / dashboard bundle | Pin clinical observation revisions, annotation/segment/asset revisions, identity mappings and derivation versions. Record selection/adjudication status, rationale, provenance, alignment and missingness; unresolved status stays unresolved. Do not independently choose the latest row from each table or discard alternative annotations. The assembled bundle need not represent a contemporaneous patient state. |

Lung anatomy is not a lesion; a nodule label does not prove malignancy, a diagnosis link or persistent identity across scans. Tracking requires separate correspondence evidence and is not implemented. Diagnosis/lobe anatomy is undated context, not current tumour coordinates. All scan-to-clinical alignment can remain null: static patient-linked visualization is possible without claiming longitudinal morphology. Generating segmentations, mesh conversion algorithms, dashboard/rendering, predictions and dynamic anatomy are not implemented here.

Before publication, check source-scoped identity, compound FKs, duplicate keys, exact source links, declared versus verified content, geometry metadata and selected input versions. Missing links remain visible; references alone do not guarantee previews/downloads or require every CT/PET volume to be landed.

References: [IDC segmentations](https://learn.canceridc.dev/dicom/derived-objects/dicom-segmentations), [IDC versioning](https://learn.canceridc.dev/data/data-versioning), [DICOM SEG spatial rules](https://dicom.nema.org/medical/dicom/current/output/chtml/part03/sect_A.51.html), [DICOM segment identity](https://dicom.nema.org/medical/dicom/current/output/chtml/part03/sect_C.8.20.4.html). Related: [architecture](../diagrams/architecture.md), [source/access context](../data-sources.md).
