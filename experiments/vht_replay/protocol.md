# Patient replay evaluation protocol v1

## Inputs and reference review

Use the LUAD archive and labelled synthetic case in `oracle.json`. For the separate independent check described in the original protocol, a reviewer independent of the implementation would run `python experiments/vht_replay/check_reference.py` from the repository root, spot-check the source line numbers and follow-up identifiers, and independently work through each synthetic arrival and correction. Record reviewer, date, archive hash, expected decisions, discrepancies and resolution. Review the identities, blocker precedence and matching rules below before signing off. Independent human reference-case verification was not completed and is outside the final experimental requirements.

### E1 · State and run correctness

Issue the real case on day 31. Before advancing, verify that the input and run contain only the day-31 record. At day 365 under the 180-day policy verify that the decision is stale (age 334), the day-245 missing token is visible, and the original run can be retrieved. Advance to day 457 and explicitly compare against both equal target rows. Return to day 31 and verify the same run ID, original input and creation time. Use a fresh app session against the same directory. Check duplicate submission, wrong patient and wrong build, unsupported input, failed write and retry. In the synthetic case, keep event day fixed while advancing arrival, then hold arrival fixed while changing event day. Compare the same run under both target revisions and verify both saved comparisons. Check duplicate delivery, conflicting same-day labels and an ineligible request. Compare canonical payloads excluding creation time.

### E2 · Evidence policy and coverage

For all roster patients apply the unlimited and 180-day policies at days 180 and 365 to identical input prefixes. Eligibility precedes evaluation. Count paired transitions and primary blockers in precedence order: unsupported cohort or clock, incompatible in-scope required evidence where resolution fails, missing dated evidence, latest known-day conflict, then stale input. Include the age boundary at 180. After issue, find the first later unambiguous supported day and report matching coverage, gap and conditional agreement with separate denominators. In a separate first-usable-day arm, reconcile the audit totals in `oracle.json` using a grouped raw TSV check. Keep unknown target availability and observed disagreement distinct. Report retrospective recorded-label agreement.

See [T7 reproduction and evidence](t7.md) for the frozen evaluation runner, the supplementary descriptive analyses and the evidence package.

### E3 · Structured single-evaluator visualization walkthrough (revision 2026-12-13)

RQ3: How do coordinated visualizations support the inspection and interpretation of evolving patient states, computational outputs and limitations in the available evidence compared with an equivalent tabular interface?

Use the same inputs and actions in both modes. Tabular provides the evidence table and research controls. Coordinated adds the interactive clinical timeline to that same presentation. One project member familiar with the system inspects both modes using the fixed reference cases below. Pin mode order and reset each task's starting scope and prepared store. Record expected and observed facts, task support, factual correctness, direct visibility versus navigation, documented action sequence/count, ambiguities/defects and screenshots. Use the classifications and acceptance criteria in the [revised E3 handover](../../docs/vht/handover-e3.md) and [results template](../../docs/vht/e3/results-template.csv). Report setup failures separately, not as interface failures. Task 3 covers preserved forecasts and temporal comparison; task 4 is contextual and separate from timeline-sensitive comparisons. A supplementary cohort drill-down check may be recorded separately. No recruited participants, second independent walkthrough, time/confidence collection or human-performance inference. Independent reference/anatomy sign-off remains separate. This supersedes the earlier E3 method only; E1/E2/E4 procedures and frozen reference inputs are unchanged.

| Prompt | Answer key |
| --- | --- |
| Identify the evidence used on real day 31 and the run's endpoint. | Name the day-31 row and `Tumor Free`, and identify the next usable recorded status after issuance as the endpoint. |
| Explain the decision on real day 365 under max age 180 and compare the old run through that day. | Name the 334-day old observation, stale decision, and the absence of a usable later visible target. |
| Retrieve the original synthetic run after correcting its target. | Show the original output and input, and distinguish the corrected evaluation from the prior evaluation. |
| Identify what a same-patient study establishes. | Identify the selected study and its own acquisition date when recorded. Clinical-day alignment requires separate evidence. Use the study supplied by T4 once its metadata and task key have been reviewed. |

Start the app through `Visuals/vht_app.py` with the same frozen archive, patient revision and prepared run IDs in each arm. Open **Patient workspace → Patient replay**, choose the **Replay collection**, explicitly pick the required real patient when applicable, and set **Presentation** to the mode specified in the pinned walkthrough. Use the following starting states for both presentations.

| Prompt | Starting state |
| --- | --- |
| Real evidence and endpoint | **Evolution**, TCGA-05-5420, clinical day 31, No age limit, cutoff-restricted replay. Inspect the supporting row in Evolution, or open **Clinical evidence** for the full source fields. Open **Models and outputs** to read the endpoint and inspect the same prepared day-31 run in both arms. |
| Real stale decision and comparison | Same patient and day-31 run as the first prompt. Start at day 365, Maximum age 180 days, cutoff-restricted replay. Read the state and eligibility in **Evolution**, then open **Models and outputs**, select the prepared day-31 run, and use **Compare with later evidence** at the active cutoff. |
| Synthetic correction | Synthetic fixture, SYNTHETIC-01, clinical day 20, arrival 4, No age limit, cutoff-restricted replay. Prepare the day-10 arrival-1 run and the comparisons at day 20 arrivals 3 and 4 before the task. In **History and provenance**, use **Issued run** and **Comparison scope** to reopen the original input and both saved evaluations. **Models and outputs** provides any explicit execution actions. |
| Same-patient study | Open **Anatomy and imaging** from replay and explicitly enter retrospective review for the T4 case. Use the bundled manifest and the same verified study and assets in both modes; record independent sign-off separately. Set the same clinical day and policy for both. Start from a freshly opened examination with the same viewer layout and source series in both arms. The provisional software walkthrough uses TCGA-50-5072 at day 0 with No age limit and its CT acquisition of 2000-02-11. Verify the exact study and assets. The completed evaluation has no independent anatomy sign-off. Record provisional or not-assessable status as appropriate. |

Keep the replay source active for the walkthrough tasks. The publication route supplies supplementary source context outside the walkthrough evidence. Record the study, series and SEG identifiers and the study asset verification with the task setup.

The [retained E3 evidence](../../docs/vht/handover-e3.md#retained-e3-evidence) distinguishes the prepared stores, partial manual evidence and three later automated presentation checks. The planned reset and ordering above define the protocol. The manual records do not establish the actual order or complete sequence of tasks. Independent sign-off remains separate.

### E4 · Processing and communication

[benchmark.json](benchmark.json) preserves the original E4 plan and its three planned failure cases. The method records exact hosts, worker/adapter/projector versions, input hashes, work sizes, times, bytes and retries for each trial. Canonical output must match sequential full replay. The planned recovery checks cover worker loss, response loss and duplicate replies. T6 demonstrated functional execution across two physical Windows hosts. Both processed validated work and the fixed-cutoff and first-usable-day payloads matched sequential replay.

The [E4 archive](e4_results/README.md) contains the executed plan, all 240 matched Windows trials, the Linux output comparison, and five separately checked synthetic recovery cases. The [E4 protocol](../../docs/vht/handover-e4.md#completed-campaign-and-evidence-access) identifies the measured revision and the original design. The [deployment and functional acceptance guide](distributed.md) supplies the reproducible T6 procedure.

## Identity and reproduction

Represent real replay as retrospective event order and synthetic replay as simulated arrivals. Hash canonical versioned selectors and evidence, model/input/policy identities and evaluation scopes. Preserve the issued payload across comparisons. Follow the [T7 reproduction commands](t7.md) for the raw reference check and formal E1/E2 run with focused software regression. Keep this evidence separate from the historical full regression and independent review. Record the frozen Git revision, executing checkout, source digest, runtime versions, command, failures, skips and review status with the results.

Prior workspace acceptance recorded 400 passing software tests and seven subtests, followed by two focused presentation checks of 15 tests each and separate browser checks. These are historical software verification records. The E3 assessment uses its own task and evidence criteria.
