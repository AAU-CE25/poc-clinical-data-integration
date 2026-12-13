# Development status · 11 December 2026 closeout

The implementation is frozen at `c2ecc315da8c6392692bf156704587ae478b1f12`. The workspace and software acceptance are complete for the frozen scope. E1/E2 were formally executed and reproduced. Independent review, solo E3 walkthrough, formal E4 and partner integration remain open. [Research questions](research-direction.md)

| Milestone | Evidence and status |
| --- | --- |
| T1–T3 | Versioned clinical normalization, cutoff projection, eligibility, issuance and comparison. Patient workflow integrates scope, state and history. |
| T4 | Existing software audit verified exact source/SEG joins and within-examination geometry for four studies. Independent and cross-examination checks remain pending. |
| T5–T6 | Full and selective cohort replay, validated batches, persisted generation publication and retry. Both physical Windows hosts processed work and the fixed-grid and first-usable-day payloads matched the sequential results. This established feasibility. |
| T6.5 | Researcher accepted the consolidated patient workspace. The historical regression passed 400 tests plus 7 subtests. Two subsequent focused presentation checks each passed 15 tests, with separate browser checks. |
| T7 | Runs 04 and 05 passed 51 combined E1/E2 checks each and matched 17 canonical exports and all three cohort digests. The corrected closeout runner reproduced those payloads with 42 fresh focused regressions and 9 separate guard tests. [Reproduce T7](../../experiments/vht_replay/t7.md) |
| T8–T9 | Evaluator and benchmark handovers are ready for review. Formal E3 and E4 have no results. [E3](handover-e3.md) · [E4](handover-e4.md) |

## E1 results and review status

The direct E1 matrix has 37 rows. For TCGA-05-5420 the day-31 run used TSV line 1479, retained its payload and creation time, had no visible usable later target at day 365 and disagreed at day 457. Both day-457 source rows remained distinct, 426 days after issuance. Age 180 passed and age 181 was stale. The fixture reproduced late arrival, correction, idempotent delivery and conflict-induced abstention. Both synthetic evaluations were retrievable alongside the original run. Fresh process and focused Streamlit checks verified history and information scope.

The initial evaluator recorded a difference for TCGA-50-5931. No first usable day exists for this patient, and the full-extract projection reports age zero for its latest conflicted day. The comparison initially expected an unavailable issuance age for that diagnostic field. The corrected audit checks the diagnostic age separately and the exported issuance age remains unavailable. The original failure and subsequent results are retained. The frozen implementation and outcome definitions were unchanged.

An external artifact-level review checked run-04 output, canonical and runner/reference hashes, manifest and JUnit results, row counts, interval identities and age-zero first-usable issuance. The original evaluation, closeout replay and that artifact review are distinct evidence. Independent group-member verification remains outstanding. [Reviewer instructions](independent-verification.md)

## E2 primary outcomes

Run-04, run-05 and the corrected closeout export reconcile to the raw-source calculation. The denominators and blocker definitions are specified in the [evaluation plan](evaluation-plan.md).

| Configuration | Issued / roster | Abstained | Matched / issued | Issued without target | Agree / matched | Disagree | Matched / roster |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Day 180, unlimited | 191/585 | 394 | 138/191 | 53 | 104/138 | 34 | 138/585 |
| Day 180, max 180 | 191/585 | 394 | 138/191 | 53 | 104/138 | 34 | 138/585 |
| Day 365, unlimited | 260/585 | 325 | 160/260 | 100 | 125/160 | 35 | 160/585 |
| Day 365, max 180 | 83/585 | 502 | 38/83 | 45 | 31/38 | 7 | 38/585 |
| First usable day, unlimited | 458/585 | 127 | 258/458 | 200 | 205/258 | 53 | 258/585 |

Day 180 had 394 missing-dated-evidence blockers under either policy. Day 365 had 325 missing-dated-evidence blockers and the cap added 177 stale blockers. At day 365, conditional agreement was 78.125% overall under unlimited age and 81.58% under max 180, a **3.45 percentage-point** increase as issuance fell from 260 to 83. For the mutually exclusive groups, the retained cases agreed at **31/38 (81.58%)**, and the excluded cases agreed at **94/122 (77.05%)** under unlimited age, a **4.53 percentage-point** difference. The other 55 excluded cases had no usable target. Retained forecasts and comparisons were identical. Selection into eligibility and matching explains the group contrast under an otherwise identical rule.

The first-usable-day arm asks about the patient-specific first and next usable labels. It abstained for 126 missing-dated-evidence cases and one latest-day conflict. All 458 issued cases had age zero. The matched forecast-to-target gaps ranged from 4 to 2,042 days with median 409.5 days.

## Supplementary results

| Exclusive evidence-age bin at day 365, unlimited | Matched | Agreements | Conditional agreement |
| --- | ---: | ---: | ---: |
| 0–30 days | 4 | 4 | 100% |
| 31–90 days | 10 | 9 | 90% |
| 91–180 days | 24 | 18 | 75% |
| 181–365 days | 122 | 94 | 77.05% |

At day 365, cumulative agreement decreased as the cap was relaxed from 30 to 90 to 180 days to unlimited (4/4, 13/14, 31/38, 125/160). The exclusive bins were nonmonotonic. At day 180 the cumulative comparisons were 8/11, 29/38, 104/138 and 104/138. The sparse young-evidence bins and changing denominators limit interpretation. These additional analyses were specified with the preliminary primary results already known.

All 1,571 matched patient/configuration rows satisfied the interval identity. At day 365 the median forecast-to-target gap increased from 187.5 to 225.5 days with the 180-day cap, and reached 798 days under that cap. The three temporal intervals and the exploratory bounded-gap availability table are separate outputs. The age cap defines eligibility at issuance. [Interpretation limits](limitations.md)

## Evidence packages

The [T7 aggregate results bundle](../../experiments/vht_replay/t7_aggregate_results/README.md) provides the report-ready tables, vector figures and provenance.

Local originals are under ignored `data/vht-t7-20261211-run-04/` and `data/vht-t7-20261211-run-05/`. The final closeout replay uses `data/vht-t7-closeout-20261211-run-02/`. These names refer to the evaluation machine. Create new outputs with the [reproduction guide](../../experiments/vht_replay/t7.md) or obtain an approved copy of the original evidence for exact comparison. Read `run-manifest.json` with `e1-correctness.csv`, `raw-reconciliation.json`, `e2-summary.csv`, paired and temporal tables and `report.md`. The latter links the vector figures. The detailed row export and observation IDs are in `per-patient.jsonl` and `observation-provenance.csv`. Saved acceptance and imaging artifacts remain separate from the formal output directories.
