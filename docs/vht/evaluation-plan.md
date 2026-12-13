# Evaluation plan

[Protocol, oracle and benchmark configuration](../../experiments/vht_replay/protocol.md) define the workloads. [Development status](development-status.md) records what has actually been executed.

| Experiment | Comparison and measures | Evidence required |
| --- | --- | --- |
| E1 · State and execution correctness | Real recorded event-order replay and known simulated arrival, revision and retry scenarios. Compare source row IDs, decisions, original record bytes, target revisions and canonical outputs. | Direct formal matrix, saved issue/evaluation records, raw source check, fresh retrieval, focused regression evidence and separately completed independent review. |
| E2 · Evidence policy and coverage | Identical LUAD evidence prefixes at days 180 and 365 under unlimited and max-180 policies. First-usable-day arm uses one patient-specific issuance day. Sensitivity uses 30/90/180/365 days and unlimited. | Full 585-patient roster, per-configuration counts, paired transitions, blocker precedence, raw TSV reconciliation, interval bins and reproducible generation digests. |
| E3 · Visualization task support | Coordinated timeline added to identical table and controls, compared with tabular presentation. Match tasks, cases and action availability in a single project-member walkthrough. | Expected/observed facts, task support, visibility, action paths/counts, ambiguity/defect evidence, setup/order notes and study-specific asset verification. No human performance claim. [E3 handover](handover-e3.md) |
| E4 · Processing and communication | Sequential full reference, full/selective replay, native/10× workloads, local and network execution, plus separate recovery cases. | Canonical per-patient and coverage equality, raw timings and bytes, deployment provenance and fault/retry outcomes. [E4 handover](handover-e4.md) |

## E2 denominators and temporal definitions

| Measure | Definition |
| --- | --- |
| Issuance coverage | Issued / roster |
| Target-matching coverage | Matched / issued |
| Conditional recorded-label agreement | Agreements / matched |
| Matched roster coverage | Matched / roster |
| Evidence age | Issuance cutoff minus supporting observation day |
| Forecast-to-target gap | Target day minus issuance cutoff |
| Observation-to-target interval | Target day minus supporting observation day. For each match this equals evidence age plus forecast-to-target gap. |

A ratio with a zero denominator is unavailable. The issued denominator includes forecasts without a usable later target. Abstention and unavailable target are distinct outcomes. Apply primary blocker precedence before evaluation. The primary target is the first usable recorded status strictly after issuance in the reviewed extract. A separate bounded-gap table describes target availability within predeclared windows using the same primary comparisons. The evidence-age cap applies at issuance and the retrospective target rule can match arbitrarily later observations present in the extract. In the first-usable-day arm the age is zero because issuance occurs on the supporting day. Gap remains measured to the next usable day.

The supplementary analyses were proposed after the preliminary primary counts were known. Report them as exploratory, with numerator and denominator for each bin. Policy subgroups overlap, and observed follow-up and eligibility differ across settings. The unit is a patient within a configuration. The 8,775 rows consist of 4 primary fixed configurations, 10 supplementary fixed configurations and 1 first-usable configuration, each with 585 patients. Repeated configurations and repeated patients cannot be treated as independent samples. [Reproduction and exports](../../experiments/vht_replay/t7.md)
