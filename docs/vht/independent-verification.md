# Independent reference and anatomy verification

Status · **Pending**. The researcher walkthrough, T7 execution, external artifact review and software regressions establish prior evidence. An independent group member should derive their own expectations from the raw records, fixture and contracts, then inspect observed behavior and retain a completed [sign-off template](review-signoff.md). The sole E3 evaluator uses the reference key openly and records sign-off status separately.

## Real reference and cohort check

1. Copy the blank sign-off to an approved review location. Record reviewer, UTC date, frozen implementation revision, executing revision, archive SHA-256, runtime and evidence directory. Verify the archive using the [source inventory](data-and-feasibility.md).
2. Read `follow_up.tsv` from the tar archive. Find patient TCGA-05-5420 by `cases.submitter_id`. Record physical lines 1479–1482, raw dates and labels, and all four `follow_ups.follow_up_id` values before consulting the oracle. Compute the supporting record, age, status and eligibility at clinical days 30, 31, 180, 211, 212, 245, 365 and 457. Track the inclusive 180/181 boundary, what a missing status does, and what equal labels on one day do to provenance.
3. Before opening the implementation results, derive the day-31 issuance input and the first usable target visible through days 365 and 457. Compute the issued-to-target interval and comparison, using the target day and the issuance clock. In a separate ignored store, follow the frozen app to issue at day 31, compare at both later cutoffs, return to day 31 and reopen in a fresh session or process. Compare the original ID, full payload, original creation time and file SHA-256. Inspect both target source rows. Keep original T7 stores read-only.
4. On raw TSV groups, form the roster from `clinical.tsv` and independently derive patient-day sets of recognized labels. Count one usable day per patient when the day has one unique recognized label, even with repeated equal rows. Count first usable issuance, second usable matches, agreements and disagreements separately. Review the grouping prerequisites before comparing the totals.
5. After saving your independent expectations, compare them against [oracle.json](../../experiments/vht_replay/oracle.json), `check_reference.py` output, the T7 direct matrix, raw reconciliation and saved records. Confirm all four source identifiers, the 180/181-day decisions, the day-245 missing token, day-457 target rows and the 585/458/258/205 totals with 53 disagreements. Record each mismatch, possible cause and disposition before signing. [Reproduction guide](../../experiments/vht_replay/t7.md)

## Synthetic reference, corrections and blockers

Read the established `synthetic_history()` deliveries in [observations.py](../../database/src/lakehouse_poc/vht_replay/observations.py). Write independent expected active IDs and status before opening the oracle. Hold event day 10 while moving arrivals 1–3. Hold arrival 2 while comparing event days 5 and 10. Identify the day-20 record before and after the correction, the duplicate delivery at arrival 6 and the conflicting labels on day 25. Verify that the day-10 arrival-1 issuer remains fixed, both day-20 evaluations can be retrieved separately at their own arrival scopes and the conflicting latest day blocks issuance.

Work through [blocker precedence](system-contracts.md) on the frozen [execution cases](../../database/tests/vht_replay/test_execution.py). Derive the expected first blocker for unsupported cohort/mode, incompatible dated required inputs where resolution fails, no dated evidence, a latest known-day conflict, and staleness. Explicitly consider a collision of incompatible and conflicted input and distinguish future or undated data from in-scope blockers. Compare against a focused run and record what was checked independently.

## Anatomy and study binding

Review the candidate CT for E3 from the tracked [imaging manifest](../../Visuals/imaging_manifest.json), the local audit and original DICOM headers. Record the actual series selected in the app. The provisional E3 study declaration is:

| Field | Declared value |
| --- | --- |
| Patient and acquisition | TCGA-50-5072 · 2000-02-11 · CT |
| Study Instance UID | `1.3.6.1.4.1.14519.5.2.1.6450.9002.288546507090256430792536709588` |
| Referenced CT Series Instance UID | `1.3.6.1.4.1.14519.5.2.1.6450.9002.138126480457862075495863975412` |
| SEG Series Instance UID | `1.2.276.0.7230010.3.1.3.17436516.2162402.1720640331.344904` |
| SEG SOP Instance UID | `1.2.276.0.7230010.3.1.4.17436516.2162402.1720640331.344905` |
| Frame of Reference UID | `1.3.6.1.4.1.14519.5.2.1.6450.9002.335436026033795321392127374176` |
| Expected CT instance inventory | 348 source instances in the prior audit |

The [audit target list](../../experiments/vht_replay/audit_studies.py) pins the four exact study, SEG-series and source-series identifiers for the two candidate serial cases, TCGA-50-5072 (2000-02-11 and 2000-04-19) and TCGA-17-Z060 (1986-12-31 and 1987-05-02). Find each SEG SOP UID in the manifest by its exact SEG-series UID and confirm it from the SEG file before reporting it. Preserve all IDs in the sign-off evidence for any additional examination reviewed.

1. Verify the patient, acquisition date, study, source series, SEG series and instance, referenced image SOPs and Frame of Reference. Check instance coverage, DICOM modality/spacing/orientation and SEG geometry. Verify asset and source-instance SHA-256 using the manifest and the prior audit where authorized. Open a representative overlay on an exact referenced image. Record the source slice, annotation role, algorithm and any issues.
2. Keep four judgments separate in the review record. **Within-examination geometry** checks this annotation against its source. **Acquisition comparability** checks coverage, modality, acquisition and reconstruction differences across studies. **Lesion correspondence** needs independent evidence relating annotations across examinations. **Clinical-day alignment** needs a verified mapping between clocks. If a link is unresolved, record what is missing and use the case only within its demonstrated scope. Patient-link-only remains the current clinical-to-imaging relationship.
3. Run the existing audit only in a new output directory when the exact assets are present. For E3 record the final study key, source IDs, layout and initial cursor and record whether reviewer-signed setup verification is available. The sole E3 evaluator may perform a technical self-check; do not count it as independent sign-off. If independent review is pending, label findings provisional; if the exact study or assets cannot be verified, mark the task not assessable.

```powershell
& .venv/Scripts/python.exe -B experiments/vht_replay/audit_studies.py --output data/vht-independent-study-audit
```
