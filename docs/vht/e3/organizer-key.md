# E3 evaluator reference key

Use these reference facts to check the interface, not to score a human participant. Use the frozen [protocol](../../../experiments/vht_replay/protocol.md) for the approved task setup and [oracle](../../../experiments/vht_replay/oracle.json) for the clinical references.

| Task | Required reference facts | Examples of interpretation errors |
| --- | --- | --- |
| 1 | TCGA-05-5420 has `Tumor Free` on day 31. The source is `follow_up.tsv` line 1479, or the exact corresponding follow-up identifier from the oracle. The issued endpoint is the next usable dated recorded tumor status strictly after issuance. | Picks a future row, treats the forecast as the record, or names survival, current state or a fixed horizon as the endpoint. |
| 2 | At active day 365 the supporting day-31 evidence is 334 days old and the 180-day cap makes it stale for new issuance. For the preserved day-31 run, no later usable target is visible at the active cutoff, so agreement is unavailable. | Treats stale status as replaced, calls the missing target a wrong forecast, or uses the later review scope. |
| 3 | The prepared day-10 arrival-1 input and forecast were `Tumor Free`. At clinical day 20, arrival 3 used `With Tumor` and disagreed. Arrival 4 used the corrected `Tumor Free` and agreed. Both evaluations attach to the same original run. | Says correction changed the original run, confuses arrival and event-day clocks, or orders the evaluations incorrectly. |
| 4 | Identifies the selected TCGA-50-5072 CT study and acquisition date 2000-02-11. It is the same patient's study with its own acquisition date and has no established mapping to the active clinical day. Check the exact study and asset bindings. Findings are provisional pending independent sign-off. If study identity or assets cannot be verified, mark the task `not_assessable`. | Treats day 0 as the scan date, infers progression, or treats patient linkage as proof of temporal alignment or lesion correspondence. |

For each mode compare the actual displayed facts with the key. Use the task support, correctness and visibility categories in the handover. Record observed defects or ambiguities, not speculative user errors. A working interface with an incorrect fact is not fully supported. A setup failure or unverifiable asset is `not_assessable`, not incorrect. For task 4 distinguish verified study identity from pending independent sign-off. Supplementary cohort check: day 365/max180 has 585 roster, 83 issued; TCGA-05-5420 has age 334 and stale decision. Check actual drill-down scope if available.

## Prepared record identity check

These are the logical IDs reproduced by T7 on the frozen inputs and **No age limit** issue policy. Preserve the matching saved records' creation metadata and file SHA-256 across the two presentation modes.

| Record | Logical ID |
| --- | --- |
| Real day-31 issuance | `3836abb2eb88db25b7c207f914fcee450b15ab35da670badce23919b98834027` |
| Synthetic day-10 arrival-1 issuance | `5cefb99855f4cb3a35bc6570c3478d808f9ae0d04293556a3061c50cf717cdee` |
| Synthetic day-20 arrival-3 comparison | `b10d8cb8e74bd067864917e37bcb19ed350c152432b44bee770816579e35df8a` |
| Synthetic day-20 arrival-4 comparison | `b55d31bbdcd261fe6c7161282cc613510921c8d821f7a05b7a7be91469ae08fb` |

Use the [anatomy verification procedure](../independent-verification.md#anatomy-and-study-binding) to check the exact study and asset bindings for task 4. Record any independent sign-off separately.
