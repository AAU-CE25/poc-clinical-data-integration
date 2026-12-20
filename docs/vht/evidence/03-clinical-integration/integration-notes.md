# Clinical integration results and logs

## Original retained experiment

`original` contains byte-identical run reports, exports, and rejected-input examples from `database\data\simulated_clinics\clinical_v1`.

| Condition | Result | Original evidence |
|---|---|---|
| Initial submission | Five canonical patients represented by clinics A/B/C; 15 source-labelled publications | `original\initial_publication.json` |
| Identical retry | Same 15 publication IDs; verification report records no rows or Delta commits | `original\initial_replay.json`, `original\verification_report.json` |
| B-001 correction | One new clinic publication; original age omitted, corrected age 72; 16 clinic publications in total | `original\correction_publication.json`, verification report |
| Original/corrected replay | Corresponding original IDs reused; no tracked row/version changes | `original\old_revision_replay.json`, `original\correction_replay.json`, `original\cli_correction_replay.json` |
| Unmapped code | Rejected; no publication; source and reason retained | `original\unmapped-code.json`, matching replay report and invalid example |
| Unmapped identity | Rejected; no publication; source and reason retained | `original\unmapped-identity.json`, matching replay report and invalid example |
| Preservation | Original immutable files and previously published bundles retained | Verification report and preservation baseline |

The shared store's 21 Gold bundles are the original five real-source bundles plus sixteen clinic publications. They are not 21 distinct people. The correction restores source information; it is not a new health observation.

## Fresh isolated test evidence

`../05-software-verification/clinical-integration` contains a separately dated run of the existing clinic tests. It covers the initial batch, exact replay, correction, all five invalid-input variants, mapping-version collision, and injected write failure/retry.

`fresh-test-artifacts` contains reports and receipts copied from those isolated test stores. These are generated test artifacts, not historical reports from the real-source clinic experiment.

In the recovery test, an OSError is injected when appending corrected clinical facts. Assertions verify that the run reports failure, the writer lock is released, the initial 15 bundles survive, and reading the old B-001 bundle gives unchanged content. After removing the injection, retry produces sixteen bundles without duplicating the participant revision. The receipts retain the failed attempt even where the final progress report has been overwritten by the successful retry.

The five rejected-input variants are: unmapped identity, unmapped value code, non-integer age, incorrect CSV headers, and contradictory upstream provenance. Tests also assert no participant table/Gold publication and no extra rejection on exact replay.

## Supporting pipeline and prediction checks

- `../05-software-verification/data-infrastructure` checks saved-plan validation, verified-download reuse, explicit missing/ambiguous XML status, and publication/retry behaviour.
- `../05-software-verification/predictions` checks archived output display, unsupported cohorts, unavailability, explicit versions, and synthetic-publication separation.
- `prediction-export-summary.json` validates the existing 585-patient archive: 509 out-of-fold, 13 refit-unseen-patient, and 63 unavailable records. These denominators are not the clinic experiment.

## Limits and chapter alignment

Sections 5.3 and 6.1 correctly scope Delta atomicity to individual tables. A validated batch is not one multi-table transaction, and the writer lock covers cooperating operations rather than distributed writers. Unpublished Silver revisions can survive a failed operation.

Section 7.2 distinguishes original run reports from fresh isolated failure tests. Neither establishes hospital interoperability or clinical validity. The old full-cohort publication count of 1,089 is not reasserted: its original publication report was unavailable locally.
