# Data Infrastructure: Recommended Next Steps & Roadmap

This document outlines the actionable technical steps and architectural roadmap identified during the data infrastructure review of the `feature/data-infrastructure` branch.

---

## 1. Immediate Operational Fixes

### 1.1 Remove Stale Writer Lock
- **Issue**: The local Delta Lakehouse directory contains an orphaned lock file left behind by a previously terminated process (`PID 3562443` on 2026-11-09).
- **Location**: `database/data/lakehouse_pilot/.writer.lock`
- **Action**:
  ```bash
  rm database/data/lakehouse_pilot/.writer.lock
  ```
  *Note: Always verify with `ps -p <PID>` that the process is dead before removing.*

### 1.2 Implement Resilient Lock Management
- **Issue**: `prototype.py:writer_lock()` relies on `os.O_CREAT | os.O_EXCL`. A crash or abrupt stop leaves the lock permanently blocking subsequent batch jobs.
- **Action**:
  - Enhance `writer_lock()` to read the lock payload upon encountering `FileExistsError`.
  - Check whether the recorded PID is still alive (`psutil.pid_exists(pid)` or `os.kill(pid, 0)`).
  - Add an optional lock expiration (TTL / heartbeat) to automatically reclaim locks older than a configurable threshold.

---

## 2. Scalability & Delta Engine Enhancements

### 2.1 Replace In-Memory Deduplication with Native Delta `MERGE`
- **Current Behavior**: `append_revisions()` in `prototype.py` calls `.to_pylist()` to load all stored keys into Python memory to check for collisions/idempotency.
- **Risk**: Becomes a memory and latency bottleneck as the cohort grows from 1,000 to tens or hundreds of thousands of records.
- **Action**:
  - Implement native Delta Lake `MERGE` operations (`table.merge(...)` in `deltalake` or via DuckDB/Polars Delta readers).
  - Match on `row_id` / `fact_id` directly in the underlying storage engine without hydrating complete tables into Python dicts.

### 2.2 Table Partitioning Strategy
- **Current Behavior**: Tables in `silver/` and `gold/` are unpartitioned flat directory structures.
- **Action**:
  - Partition high-cardinality tables by project/cohort:
    ```python
    partition_by = ["project_id"]  # or ["collection"] / ["source_system"]
    ```
  - Enables partition pruning during dashboard filtering (e.g. filtering specifically for TCGA-LUAD or TCGA-LUSC).

### 2.3 Orphan Silver Record Cleanup (Compaction / Vacuum)
- **Current Behavior**: Silver rows are appended before Gold bundles commit. A failure during batch ingestion can leave unreferenced Silver rows.
- **Action**:
  - Implement a garbage-collection / vacuum routine that identifies Silver rows not referenced by any Gold `patient_bundles` or audit records.
  - Establish a scheduled `VACUUM` policy that respects the required time-travel retention period.

---

## 3. Data Harmonization & Semantic Modeling

### 3.1 Temporal Alignment of Imaging & Clinical Observations
- **Current Status**: In `silver/annotations`, `clinical_day` is `None` and `alignment_status` is `"unknown_unaligned"`.
- **Action**:
  - Define explicit relative time-delta offsets between DICOM `StudyDate` / `SeriesDate` and the patient's initial pathologic diagnosis date (`days_to_initial_pathologic_diagnosis`).
  - Standardize day-zero reference points across imaging, radiation, surgeries, and drug administrations to enable accurate longitudinal clinical timelines.

### 3.2 Binary Asset Integrity Verification
- **Current Status**: 3D surface meshes (`.stl`) and DICOM SEG segmentations are recorded by external paths and declared SHA-256 hashes, with `integrity_status: "not_checked"`.
- **Action**:
  - Add an optional `--verify-assets` pipeline mode to verify physical presence and SHA-256 integrity of local mesh/DICOM files upon publication.
  - Record verified byte sizes and verification timestamps in `silver/model_assets`.

### 3.3 Standards Evolution (FHIR / mCODE / OMOP)
- **Current Status**: Simulated clinics use custom JSON, CSV, and XML formats.
- **Action**:
  - Evolve the harmonization schema toward standard **HL7 FHIR** with the **mCODE** (Minimal Common Oncology Data Elements) profile for cancer staging, genomics, and treatments.
  - Consider an optional **OMOP Common Data Model** analytical export for standardized cohort discovery.
