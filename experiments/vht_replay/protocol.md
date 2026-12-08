# Patient replay evaluation protocol v1

## Inputs and reference review

Use the LUAD archive and labelled synthetic case in `oracle.json`. Before accepting the reference, a reviewer independent of the implementation should run `python experiments/vht_replay/check_reference.py` from the repository root, spot-check the source line numbers and follow-up identifiers, and independently work through each synthetic arrival and correction. Record reviewer, date, archive hash, expected decisions, discrepancies and resolution. Review the identities, blocker precedence and matching rules below before signing off. Independent human review is pending.

### E1 · State and run correctness

Issue the real case on day 31. Before advancing, verify that the input and run contain only the day-31 record. At day 365 under the 180-day policy verify that the decision is stale (age 334), the day-245 missing token is visible, and the original run can be retrieved. Advance to day 457 and explicitly compare against both equal target rows. Return to day 31 and verify the same run ID, original input and creation time. Use a fresh app session against the same directory. Check duplicate submission, wrong patient and wrong build, unsupported input, failed write and retry. In the synthetic case, keep event day fixed while advancing arrival, then hold arrival fixed while changing event day. Compare the same run under both target revisions and verify both saved comparisons. Check duplicate delivery, conflicting same-day labels and an ineligible request. Compare canonical payloads excluding creation time.

### E2 · Evidence policy and coverage

For all roster patients apply the unlimited and 180-day policies at days 180 and 365 to identical input prefixes. Eligibility precedes evaluation. Count paired transitions and primary blockers in precedence order: unsupported cohort or clock, incompatible in-scope required evidence where resolution fails, missing dated evidence, latest known-day conflict, then stale input. Include the age boundary at 180. After issue, find the first later unambiguous supported day and report matching coverage, gap and conditional agreement with separate denominators. In a separate first-usable-day arm, reconcile the audit totals in `oracle.json` using a grouped raw TSV check. Keep unknown target availability and observed disagreement distinct. Report retrospective recorded-label agreement.

### E3 · Interaction tasks and scoring

Use the same inputs and actions in the coordinated and tabular modes. Counterbalance order and cases. Score each item correct when all listed facts are identified. Record errors, descriptive completion time and confidence, and retain anonymous responses. If recruiting peers is infeasible, arrange two independent structured walkthroughs and capture reachable tasks, ambiguity and defects.

| Prompt | Answer key |
| --- | --- |
| Identify the evidence used on real day 31 and the run's endpoint. | Name the day-31 row and `Tumor Free`, and identify the next usable recorded status after issuance as the endpoint. |
| Explain the decision on real day 365 under max age 180 and compare the old run through that day. | Name the 334-day old observation, stale decision, and the absence of a usable later visible target. |
| Retrieve the original synthetic run after correcting its target. | Show the original output and input, and distinguish the corrected evaluation from the prior evaluation. |
| Identify what a same-patient study establishes. | Identify the selected study and its own acquisition date when recorded. Clinical-day alignment requires separate evidence. Use the study supplied by T4 once its metadata and task key have been reviewed. |

### E4 · Processing and communication

`benchmark.json` pins the configurations and output equivalence check for later replay and worker work. Record exact hosts, worker/adapter/projector versions, input hashes, work sizes, times, bytes and retries for each trial. Canonical output must match sequential full replay. Compare recovery after worker loss, response loss and duplicate replies. No benchmark or deployment has been run for this checkpoint. Two physical hosts are unverified. If necessary use separate networked instances on one host and report that deployment.

## Identity and reproduction

Represent real replay as retrospective event order and synthetic replay as simulated arrivals. Hash canonical versioned selectors and evidence, model/input/policy identities and evaluation scopes. Preserve the issued payload across comparisons. Verify the archive and references with the script below, then run `python -m pytest -q -ra Visuals/tests database/tests` with the project environment. Record the Git revision, source digest, runtime versions, command, failures, skips and review status with the results.
