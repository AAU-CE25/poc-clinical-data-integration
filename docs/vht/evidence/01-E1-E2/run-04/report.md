# T7 · Formal E1 and E2 evidence

The archived LUAD cohort was replayed in recorded event order. The endpoint was the next usable recorded tumor status. The persistence baseline returns the eligible supporting label unchanged and has no fitted parameters.

## E1 reconstruction and record preservation

`e1-correctness.csv` gives expected and observed behavior, evidence locations and verification methods. `e1-correctness.json` retains structured values. `real-records/` and `synthetic-records/` contain the formal issued records and comparisons. `e1-reopened.json` captures the fresh-process retrieval with original creation metadata. The manifest identifies separately executed software regression evidence and records discrepancies.

## E2 primary comparison and first-usable-day arm

| Cutoff | Max age (days) | Roster | Eligible | Issued | Abstained | Matched | No target | Agree | Disagree |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 180 | Unlimited | 585 | 191 | 191 | 394 | 138 | 53 | 104 | 34 |
| 180 | 180 | 585 | 191 | 191 | 394 | 138 | 53 | 104 | 34 |
| 365 | Unlimited | 585 | 260 | 260 | 325 | 160 | 100 | 125 | 35 |
| 365 | 180 | 585 | 83 | 83 | 502 | 38 | 45 | 31 | 7 |
| First usable | Unlimited | 585 | 458 | 458 | 127 | 258 | 200 | 205 | 53 |

| Cutoff | Max age (days) | Issuance | Target matching | Conditional agreement | Matched / roster | Median forecast-to-target gap (days) |
| --- | --- | --- | --- | --- | --- | --- |
| 180 | Unlimited | 191/585 (32.6%) | 138/191 (72.3%) | 104/138 (75.4%) | 138/585 (23.6%) | 348.5 |
| 180 | 180 | 191/585 (32.6%) | 138/191 (72.3%) | 104/138 (75.4%) | 138/585 (23.6%) | 348.5 |
| 365 | Unlimited | 260/585 (44.4%) | 160/260 (61.5%) | 125/160 (78.1%) | 160/585 (27.4%) | 187.5 |
| 365 | 180 | 83/585 (14.2%) | 38/83 (45.8%) | 31/38 (81.6%) | 38/585 (6.5%) | 225.5 |
| First usable | Unlimited | 458/585 (78.3%) | 258/458 (56.3%) | 205/258 (79.5%) | 258/585 (44.1%) | 409.5 |

### Primary blockers in precedence order

| Cutoff | Max age (days) | Unsupported | Incompatible | Missing dated evidence | Latest-day conflict | Stale |
| --- | --- | --- | --- | --- | --- | --- |
| 180 | Unlimited | 0 | 0 | 394 | 0 | 0 |
| 180 | 180 | 0 | 0 | 394 | 0 | 0 |
| 365 | Unlimited | 0 | 0 | 325 | 0 | 0 |
| 365 | 180 | 0 | 0 | 325 | 0 | 177 |
| First usable | Unlimited | 0 | 0 | 126 | 1 | 0 |

### Paired eligibility transitions

Outcomes use the unlimited policy for groups eligible under it. The retained forecasts and their comparisons are identical across policies. Rows with zero forecasts have zero comparison counts and unavailable conditional agreement.

| Cutoff | Unlimited eligible | Max 180 eligible | Patients | Matched | No target | Agree | Disagree | Conditional agreement |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 180 | Yes | Yes | 191 | 138 | 53 | 104 | 34 | 104/138 (75.4%) |
| 180 | Yes | No | 0 | 0 | 0 | 0 | 0 | 0/0 (unavailable) |
| 180 | No | Yes | 0 | 0 | 0 | 0 | 0 | 0/0 (unavailable) |
| 180 | No | No | 394 | 0 | 0 | 0 | 0 | 0/0 (unavailable) |
| 365 | Yes | Yes | 83 | 38 | 45 | 31 | 7 | 31/38 (81.6%) |
| 365 | Yes | No | 177 | 122 | 55 | 94 | 28 | 94/122 (77.0%) |
| 365 | No | Yes | 0 | 0 | 0 | 0 | 0 | 0/0 (unavailable) |
| 365 | No | No | 325 | 0 | 0 | 0 | 0 | 0/0 (unavailable) |

The policy comparison holds the day and evidence prefix fixed for every patient. At day 180 the two policies selected the same cases. At day 365 the 180-day cap withheld 177 forecasts, leaving 83 of the 260 eligible under unlimited age. In the retained group 31/38 (81.6%) matched labels agreed. The excluded group had 94/122 (77.0%) agreement among its matched forecasts under unlimited age. The conditional agreement difference reflects selection into eligibility and matching. Both groups used the same deterministic rule.

The first-usable-day arm asks how often a patient’s initial usable recorded status agrees with the next usable recorded status and uses a different issuance day for each patient. Supporting evidence age is zero at issuance in this arm. The raw TSV contains 397 patients with at least two recorded days of any tumor-status usability. Only 258 patients have two distinct unambiguous supported status days. Repeated equal rows within a day contribute provenance to one usable day. Undated rows, missing or unsupported values and conflicting known-label days cannot provide a usable status day. The observed first-to-next gap spans 4 to 2042 days, with median 409.5 days.

## Supplementary exploratory analysis

The unlimited and 180-day results were already known when the additional thresholds and interval analyses were proposed. The policy comparisons reuse the same patients and are descriptive.

| Cutoff | Max age (days) | Abstained | Issuance | Target matching | Conditional agreement | Disagree |
| --- | --- | --- | --- | --- | --- | --- |
| 180 | Unlimited | 394 | 191/585 (32.6%) | 138/191 (72.3%) | 104/138 (75.4%) | 34 |
| 180 | 30 | 566 | 19/585 (3.2%) | 11/19 (57.9%) | 8/11 (72.7%) | 3 |
| 180 | 90 | 527 | 58/585 (9.9%) | 38/58 (65.5%) | 29/38 (76.3%) | 9 |
| 180 | 180 | 394 | 191/585 (32.6%) | 138/191 (72.3%) | 104/138 (75.4%) | 34 |
| 180 | 365 | 394 | 191/585 (32.6%) | 138/191 (72.3%) | 104/138 (75.4%) | 34 |
| 365 | Unlimited | 325 | 260/585 (44.4%) | 160/260 (61.5%) | 125/160 (78.1%) | 35 |
| 365 | 30 | 573 | 12/585 (2.1%) | 4/12 (33.3%) | 4/4 (100.0%) | 0 |
| 365 | 90 | 551 | 34/585 (5.8%) | 14/34 (41.2%) | 13/14 (92.9%) | 1 |
| 365 | 180 | 502 | 83/585 (14.2%) | 38/83 (45.8%) | 31/38 (81.6%) | 7 |
| 365 | 365 | 325 | 260/585 (44.4%) | 160/260 (61.5%) | 125/160 (78.1%) | 35 |

[Coverage versus agreement (PDF)](figures/coverage-versus-agreement.pdf). Policies plotted at the same point had the same issuance coverage and conditional agreement.

### Temporal intervals

Evidence age is issuance cutoff minus supporting observation day. Forecast-to-target gap is target day minus issuance cutoff. Observation-to-target interval is target day minus supporting observation day. Their arithmetic identity was checked across 1571 matched patient/configuration rows, including repeated analysis configurations. The evidence-age policy limits the age of inputs at issuance. The primary target remains the first usable later label at any later day in the reviewed extract.

Each cell below gives agreements divided by matched cases within the bin. This table uses the unlimited primary configurations, one patient row per cutoff. The full bins for all arms and the separate bounded-gap target-availability counts are in `temporal-bins.csv` and `exploratory-target-availability.csv`.

| Cutoff | Interval | 0–30 d | 31–90 d | 91–180 d | 181–365 d | >365 d |
| --- | --- | --- | --- | --- | --- | --- |
| 180 | Evidence age | 8/11 (72.7%) | 21/27 (77.8%) | 75/100 (75.0%) | 0/0 (unavailable) | 0/0 (unavailable) |
| 180 | Forecast-to-target gap | 1/2 (50.0%) | 2/4 (50.0%) | 6/9 (66.7%) | 46/60 (76.7%) | 49/63 (77.8%) |
| 180 | Observation-to-target interval | 0/0 (unavailable) | 0/0 (unavailable) | 2/5 (40.0%) | 19/25 (76.0%) | 83/108 (76.9%) |
| 365 | Evidence age | 4/4 (100.0%) | 9/10 (90.0%) | 18/24 (75.0%) | 94/122 (77.0%) | 0/0 (unavailable) |
| 365 | Forecast-to-target gap | 7/9 (77.8%) | 22/29 (75.9%) | 28/36 (77.8%) | 50/59 (84.7%) | 18/27 (66.7%) |
| 365 | Observation-to-target interval | 0/0 (unavailable) | 1/1 (100.0%) | 6/7 (85.7%) | 27/33 (81.8%) | 91/119 (76.5%) |

[Conditional agreement by temporal interval (PDF)](figures/temporal-agreement-unlimited.pdf). Under unlimited age, day-180 comparisons in the three forecast-gap bins through 180 days total 15 matches. At day 365, 50/59 (84.7%) agreed at gaps of 181–365 days and 18/27 (66.7%) at gaps above 365 days. The two cutoffs show different descriptive patterns.

Irregular recording, varying matched fractions and sparse bins limit comparisons. Repeated patient/configuration rows do not supply independent observations for inference. These results support no threshold selection or claim of clinically validated predictive performance.

## Limitations and review

The frozen extract supplies diagnosis-relative recorded event days. Actual historical information availability and clinical onset are unknown. SYNTHETIC-01 specifies a simulated arrival and correction sequence. Missing later targets describe record availability and have no agreement value. The archived diagnosis-origin Cox outputs are a separate component. Independent human reference-case verification is pending.
