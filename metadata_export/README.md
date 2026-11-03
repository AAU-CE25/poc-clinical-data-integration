# Data metadata export — visualisation proof of concept

Exported 29 October 2026 from the validated visualisation handoff, after preparing both uploaded segmentation batches. This is a metadata-only export, not the full runnable project. No DICOM pixels, meshes, complete clinical tables or model outputs are included.

## Start here

- **imaging_metadata.csv:** one row per segmentation object; easiest imaging overview to inspect or import into a database.
- **imaging_manifest.json:** the populated preparation manifest with all 36 annotation objects, geometry, source identities, mesh references and checksums. The runnable handoff ZIP intentionally starts with an empty manifest; notebook 04 generates this populated form.
- **SOURCE_INVENTORY.json:** the original SEG objects, source checksums, series/SOP/study IDs, annotation groups and original download paths. The `series_uid` values identify the series used by the IDC downloader.
- **segment_metadata.csv:** individual labelled segments within each object, including source labels, algorithm metadata and voxel counts. These rows are segments, not patients or additional scans.
- **patient_coverage.csv:** all 585 clinical patient IDs with counts of follow-up records, imaging studies and annotation objects; includes split-assignment availability.
- **clinical_table_schema.csv:** all columns of the four prepared clinical tables, inferred CSV types, missing-value counts and notes. Inferred types describe the present files, not a formally agreed database schema.
- **dataset_summary.json:** file-level row counts, patient counts, checksums and source limitations.
- **cohorts.json:** the dashboard's clinical-table configuration.

## Data used

The configured cohort is **TCGA-LUAD**. LUSC support has been considered in the code design, but no LUSC data are included in this snapshot.

| Prepared clinical table | Rows | Distinct patients |
|---|---:|---:|
| patient_baseline.csv | 585 | 585 |
| patient_timeline.csv | 2,461 | 521 |
| patient_anatomy.csv | 585 | 585 |
| patient_split.csv | 499 | 499 |

Not all patients have complete baseline information or usable dated follow-ups. The timeline includes missing times and responses; the row total is not a count of usable prediction updates. Existing splits contain 299 training, 100 validation and 100 test patients. The dashboard shows all 585 baseline-table patients; this does not change model-training assignments.

The recorded source clinical archive is `clinical.project-tcga-luad.2026-10-02.tar.gz`. The baseline/timeline/split tables came from the existing project checkpoint and were not rebuilt during this handoff. The archive and original baseline/timeline transformation notebooks are not included here, so this export documents the prepared data rather than claiming full raw-to-table reproducibility.

Imaging consists of existing DICOM BINARY SEG annotations obtained through IDC:

| Annotation group | SEG objects | Distinct patients |
|---|---:|---:|
| Lung and FDG tumour | 20 | 18 |
| Lung and nodule, including corrected variants | 16 | 10 |
| Combined, after patient deduplication | 36 | 22 |

The combined collection covers **28 distinct imaging studies**. Six patients appear in both annotation groups. Multiple annotations for a study are separate versions, not additional visits. The three radiologist-corrected nodule objects are identified by their source SeriesDescription; AI/correction metadata is preserved.

## Joining the records

- Join clinical and imaging records using **cohort_id + patient_id**. The per-cohort clinical CSVs may only carry patient_id; the cohort comes from cohorts.json.
- Identify an imaging study using cohort_id, patient_id and study_uid.
- Identify an annotation object using the study identity plus seg_sop_uid. Do not collapse all annotation objects for a patient into one record.
- Join imaging_metadata.csv to segment_metadata.csv using the annotation identity, especially seg_sop_uid.
- Join SOURCE_INVENTORY.json to imaging_manifest.json using sop_uid = seg_sop_uid. Their source hashes have been checked to agree for all 36 objects.
- Preserve follow_up_id and diagnosis_id as clinical source references. Several follow-up records can occur on the same day.

## Time and interpretation

Every imaging `clinical_day` is null: the de-identified scan dates have not been aligned to clinical follow-up days. Matching a patient does not establish matching observation time. The scan is not updated when the clinical timeline slider moves.

`index_date` in the prepared baseline table is a source reference label such as `Diagnosis`, not a calendar date. The clinical follow-up `day` field is relative to the configured recorded-diagnosis reference. Missing time values need explicit treatment before modelling or replay.

Diagnosis-region anatomy is undated context, not current lesion position. Nodules retain the source label and are not automatically classified as malignant tumours. Missing/empty annotations are not evidence that disease is absent. TCGA-50-8459's lung/nodule object contains only a lung annotation; its irregular source boundaries were retained.

## Paths and geometry

All paths in the manifest and inventory are relative to the runnable project root. They refer to files in the complete handoff or files generated by notebook 04, **not files included in this metadata ZIP**. Keep this export separate; it is not an installation patch and should not overwrite a teammate's runtime manifest.

The original SEG filenames were shortened in the handoff for portability without changing their bytes or DICOM IDs. Use UIDs and checksums rather than matching filenames across computers. Generated STL checksums refer to this validated preparation run; regenerated outputs can differ across dependency versions.

Source surfaces use DICOM LPS coordinates in millimetres. The viewer converts all surfaces together to RAS. Source labels, spacing, reconstruction affine, voxel counts and annotation availability are retained in the full manifest. The full original CT/PET volumes are not part of the current visualisation package.

There are currently no connected prediction outputs in this export. A future prediction interface must additionally define its endpoint, prediction time, horizon/time origin, model version and input observations.
