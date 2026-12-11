# Patient replay evaluation protocol v1

## Inputs and reference review

Use the LUAD archive and labelled synthetic case in `oracle.json`. Before accepting the reference, a reviewer independent of the implementation should run `python experiments/vht_replay/check_reference.py` from the repository root, spot-check the source line numbers and follow-up identifiers, and independently work through each synthetic arrival and correction. Record reviewer, date, archive hash, expected decisions, discrepancies and resolution. Review the identities, blocker precedence and matching rules below before signing off. Independent human review is pending.

### E1 · State and run correctness

Issue the real case on day 31. Before advancing, verify that the input and run contain only the day-31 record. At day 365 under the 180-day policy verify that the decision is stale (age 334), the day-245 missing token is visible, and the original run can be retrieved. Advance to day 457 and explicitly compare against both equal target rows. Return to day 31 and verify the same run ID, original input and creation time. Use a fresh app session against the same directory. Check duplicate submission, wrong patient and wrong build, unsupported input, failed write and retry. In the synthetic case, keep event day fixed while advancing arrival, then hold arrival fixed while changing event day. Compare the same run under both target revisions and verify both saved comparisons. Check duplicate delivery, conflicting same-day labels and an ineligible request. Compare canonical payloads excluding creation time.

### E2 · Evidence policy and coverage

For all roster patients apply the unlimited and 180-day policies at days 180 and 365 to identical input prefixes. Eligibility precedes evaluation. Count paired transitions and primary blockers in precedence order: unsupported cohort or clock, incompatible in-scope required evidence where resolution fails, missing dated evidence, latest known-day conflict, then stale input. Include the age boundary at 180. After issue, find the first later unambiguous supported day and report matching coverage, gap and conditional agreement with separate denominators. In a separate first-usable-day arm, reconcile the audit totals in `oracle.json` using a grouped raw TSV check. Keep unknown target availability and observed disagreement distinct. Report retrospective recorded-label agreement.

See [T7 reproduction and evidence](t7.md) for the frozen evaluation runner, the supplementary descriptive analyses and the evidence package.

### E3 · Interaction tasks and scoring

Use the same inputs and actions in both modes. Tabular provides the evidence table and research controls. Coordinated adds the interactive clinical timeline to that same presentation. E3 evaluates visually augmented tabular presentation against tabular presentation. Counterbalance order and cases. Score each item correct when all listed facts are identified. Record errors, descriptive completion time and confidence, and retain anonymous responses. If recruiting peers is infeasible, arrange two independent structured walkthroughs and capture reachable tasks, ambiguity and defects.

| Prompt | Answer key |
| --- | --- |
| Identify the evidence used on real day 31 and the run's endpoint. | Name the day-31 row and `Tumor Free`, and identify the next usable recorded status after issuance as the endpoint. |
| Explain the decision on real day 365 under max age 180 and compare the old run through that day. | Name the 334-day old observation, stale decision, and the absence of a usable later visible target. |
| Retrieve the original synthetic run after correcting its target. | Show the original output and input, and distinguish the corrected evaluation from the prior evaluation. |
| Identify what a same-patient study establishes. | Identify the selected study and its own acquisition date when recorded. Clinical-day alignment requires separate evidence. Use the study supplied by T4 once its metadata and task key have been reviewed. |

Start the app through `Visuals/vht_app.py` with the same frozen archive, patient revision and prepared run IDs in each arm. Open **Patient workspace → Patient replay**, choose the **Replay collection**, explicitly pick the required real patient when applicable, and set **Presentation** to the assigned mode. Use the following starting states for both presentations.

| Prompt | Starting state |
| --- | --- |
| Real evidence and endpoint | **Evolution**, TCGA-05-5420, clinical day 31, No age limit, cutoff-restricted replay. Inspect the supporting row in Evolution, or open **Clinical evidence** for the full source fields. Open **Models and outputs** to read the endpoint and inspect the same prepared day-31 run in both arms. |
| Real stale decision and comparison | Same patient and day-31 run as the first prompt. Start at day 365, Maximum age 180 days, cutoff-restricted replay. Read the state and eligibility in **Evolution**, then open **Models and outputs**, select the prepared day-31 run, and use **Compare with later evidence** at the active cutoff. |
| Synthetic correction | Synthetic fixture, SYNTHETIC-01, clinical day 20, arrival 4, No age limit, cutoff-restricted replay. Prepare the day-10 arrival-1 run and the comparisons at day 20 arrivals 3 and 4 before the task. In **History and provenance**, use **Issued run** and **Comparison scope** to reopen the original input and both saved evaluations. **Models and outputs** provides any explicit execution actions. |
| Same-patient study | Open **Anatomy and imaging** from replay and explicitly enter retrospective review for the T4 case. Use the bundled manifest and the same reviewer-confirmed study and assets in both arms. Set the same clinical day and policy for both. Start from a freshly opened examination with the same viewer layout and source series in both arms. The provisional software walkthrough uses TCGA-50-5072 at day 0 with No age limit and its CT acquisition of 2000-02-11. Independent confirmation of the study, its task key and available assets is pending. |

Keep the replay source active for the scored tasks. The publication route supplies supplementary source context outside the scored evidence. Record the study, series and SEG identifiers and the study asset verification with the task setup.

### E4 · Processing and communication

`benchmark.json` pins the formal E4 configurations and output equivalence check. Record exact hosts, worker/adapter/projector versions, input hashes, work sizes, times, bytes and retries for each trial. Canonical output must match sequential full replay. Compare recovery after worker loss, response loss and duplicate replies. T6 demonstrated functional execution across two physical Windows hosts. Both processed validated work and the fixed-cutoff and first-usable-day payloads matched sequential replay. Formal E4 benchmarking remains pending. If necessary use separate networked instances on one host and report that deployment.

## Identity and reproduction

Represent real replay as retrospective event order and synthetic replay as simulated arrivals. Hash canonical versioned selectors and evidence, model/input/policy identities and evaluation scopes. Preserve the issued payload across comparisons. Follow the [T7 reproduction commands](t7.md) for the raw reference check and formal E1/E2 run with focused software regression. Keep this evidence separate from the historical full regression and independent review. Record the frozen Git revision, executing checkout, source digest, runtime versions, command, failures, skips and review status with the results.
