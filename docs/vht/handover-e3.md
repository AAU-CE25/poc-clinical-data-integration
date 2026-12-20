# E3 visualization walkthrough protocol and evidence

**RQ3:** How do coordinated visualizations support the inspection and interpretation of evolving patient states, computational outputs and limitations in the available evidence compared with an equivalent tabular interface?

The test compares **Coordinated** and **Tabular** presentations of the same replay. Coordinated adds the interactive clinical timeline to the evidence table and controls. Both modes use the same source, evidence, actions, settings, record identities and reference facts. The previous participant-study and two-reviewer fallback are superseded by this single project-member walkthrough. Keep the implementation frozen.

The original participant-oriented procedure is preserved in Git at `8375859aa8dd70000aa0f22013a420a4ae7f1196`. The 13 December 2026 amendment at `cb4a966efb6ae4630cbaa987a907d3055d470f96` defines the solo method below. The report describes a walkthrough by a project member familiar with the system. The [retained evidence](#retained-e3-evidence) documents preparation, manual observations and separate automated checks. The protocol below preserves the planned mode order and reset rules. The manual record establishes selected observations, with mode order, timing, action counts and complete use of each prepared copy unrecorded.

## Preflight checklist

- [ ] Confirm frozen app, archive hash, app runtime and local loopback launch; pin browser, viewport, display scale and initial state.
- [ ] Pin the task set, mode order, required facts, action-count rules and criteria below before collecting observations.
- [ ] Obtain/regenerate prepared records, reopen them in a fresh session and record full run/evaluation IDs, hashes, revision and archive SHA-256. Verify equivalence.
- [ ] Verify the exact CT study, source, SEG, layout, role and cursor against the manifest and original assets. Record whether independent review is signed or pending; do not present self-check as independent. If assets/identity cannot be established, mark task 4 not assessable.
- [ ] Pilot navigation, record any setup issue and pin the final task sheet, key and design. Pilot/software checks are not formal results.

## Prepare portable records

Use the immutable stores from a completed [T7 run](../../experiments/vht_replay/t7.md) or an approved exact copy. Use a fresh output directory for each presentation condition so comparison writes stay isolated. The paths in this example are relative to the repository root.

```powershell
$e3T7 = (Resolve-Path 'data/vht-t7-a').Path
$e3Store = Join-Path $PWD ('data/vht-e3-prepared-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $e3Store -ErrorAction Stop | Out-Null
$e3Sources = @{
    'real-records' = @('runs', 'manifests', 'evidence')
    'synthetic-records' = @('runs', 'fixtures', 'evaluations')
}
foreach ($e3Group in $e3Sources.Keys) {
    $e3GroupRoot = Join-Path $e3T7 $e3Group
    foreach ($e3Kind in $e3Sources[$e3Group]) {
        $e3Source = Join-Path $e3GroupRoot $e3Kind
        foreach ($e3File in (Get-ChildItem -LiteralPath $e3Source -Recurse -File -ErrorAction Stop)) {
            $e3Relative = $e3File.FullName.Substring($e3GroupRoot.Length + 1)
            $e3Target = Join-Path $e3Store $e3Relative
            if (Test-Path -LiteralPath $e3Target) { throw "Prepared record collision: $e3Relative" }
            New-Item -ItemType Directory -Path (Split-Path -Parent $e3Target) -Force | Out-Null
            Copy-Item -LiteralPath $e3File.FullName -Destination $e3Target -ErrorAction Stop
            if ((Get-FileHash -LiteralPath $e3File.FullName).Hash -ne (Get-FileHash -LiteralPath $e3Target).Hash) {
                throw "Prepared record copied with different bytes: $e3Relative"
            }
        }
    }
}
$env:VHT_REPLAY_ROOT = $e3Store
& .venv/Scripts/python.exe -B -m streamlit run Visuals/vht_app.py --server.address 127.0.0.1
```

The real comparison is left to the evaluator's explicit action. The prepared real run is the original day-31 issuance. The synthetic store includes the day-10 arrival-1 issuance and both day-20 comparisons at arrivals 3 and 4. Preserve portable stores without rewriting timestamps or IDs. If preparing through the app instead, issue once in **Models and outputs** at the established issue scope, then save only the specified synthetic comparisons after advancing. Record the generated file hashes and IDs before copying. Use the same prepared bytes for both modes. Confirm expected payloads against the [organizer key](e3/organizer-key.md).

## Start each task from the specified state

Use **Patient workspace → Patient replay**. Select **Replay collection**, choose the explicit case, set **Presentation**, then check the clinical day, policy, section and information scope.

| Task | Starting state and setup checks |
| --- | --- |
| 1 · Evidence and endpoint | **Evolution**, TCGA-05-5420, clinical day 31, **No age limit**, cutoff-restricted. The one prepared day-31 run is available under **Models and outputs → Issued run**. **Clinical evidence** supplies the detailed source fields. |
| 2 · Stale evidence and comparison | Same patient and prepared day-31 run. Start at day 365, **Maximum age 180 days**, cutoff-restricted, **Evolution**. The evaluator opens **Models and outputs**, selects the day-31 run and explicitly uses **Compare with later evidence** at the active scope. |
| 3 · Synthetic revision | **Synthetic fixture**, SYNTHETIC-01, day 20, arrival 4, **No age limit**, cutoff-restricted. Start at **History and provenance**. The evaluator selects **Issued run** and reopens the two saved evaluations under **Comparison scope**. |
| 4 · Study context | Provisional TCGA-50-5072, day 0, **No age limit**. Open **Anatomy and imaging**, explicitly enter retrospective review and select the CT of 2000-02-11 under **Imaging study**. Select the same verified source series, SEG, layout and initial cursor in both modes. Keep replay active and avoid **Open selected publication** for the walkthrough task. [Anatomy verification](independent-verification.md#anatomy-and-study-binding) |

Task 4 is a reference task for contextual interpretation. It uses the anatomy section, where the clinical timeline does not directly change the task interface. Report it separately from timeline-sensitive tasks. Do not attribute differences in this task to the timeline.

## Walkthrough procedure and acceptance criteria

The E3 owner is the sole evaluator and is already familiar with the system and expected answers. This is a structured comparative inspection of representations and task support, not a participant study. There is no recruitment, consent procedure for study participants, participant scoring, timing, confidence collection or independent second walkthrough requirement. Independent human reference-case and anatomy verification were not completed and are outside the final experimental requirements.

1. Before inspection, pin the app revision, archive, reference key, case selectors, exact assets, planned mode order (for example Tabular then Coordinated for every core task), allowed actions and recording rules. Record the actual order and deviations. Both modes use identical source evidence, controls, prepared records and initial scope; only the timeline differs. Reset scope and use byte-identical fresh copies of the prepared store for each task/mode to prevent cross-condition writes. Do not tune the implementation to favor either mode.
2. For each of tasks 1–4, inspect both modes using the same required facts in the reference key. Write down what the screen shows, where the fact appears, the action sequence and a screenshot or other evidence. Check against the source/reference facts. Deliberately look for ambiguities (e.g. stale vs missing, record vs forecast, correction vs event, patient linkage vs clock alignment). Record concrete evidence, not assumed user errors.
3. Classify each task/mode as `supported` (all required facts correct and reachable), `partially_supported` (some required facts absent or incorrect), `unsupported` (working setup cannot support the task), or `not_assessable` (setup/asset failure). Separately record factual correctness (`correct`, `incorrect`, `incomplete`, `not_assessable`), information visibility (`direct`, `navigation_required`, `not_visible`, `not_assessable`) and observed ambiguities/defects. Record action count along a documented, reproducible path; count deliberate clicks, selections and navigation actions after the starting state, not pointer motion, passive reading or setup. Do not call it the minimum or a measure of user effort. Record `0` only for a fact/path actually visible without actions. Use `not_applicable` if not meaningful and leave unperformed fields blank. A missing target correctly shown as unavailable is not a defect.
4. Optionally inspect cohort-to-patient drill-down as a supplementary task: at LUAD day 365, max age 180, compare the roster/issued counts (585/83) to T7 and open the TCGA-05-5420 stale case if the existing filter exposes it. Verify the cutoff/policy and stale evidence age 334. Record actual controls and any limitation, or mark not assessable. This checks workspace continuity; do not aggregate it with core timeline comparisons or claim that both presentation modes affect the cohort page.
5. Report a task-by-mode matrix with expected vs observed facts, visibility, action paths/counts, screenshots, defects, setup limitations and a balanced comparison of representations. Task 3 covers both temporal comparison and forecast preservation; task 4 is contextual, not a timeline-specific comparison. Do not aggregate not-assessable tasks as failures or present counts as participant accuracy. No statistical inference, user performance, clinical benefit, usability effectiveness or generalizable preference claim.

Acceptance is completion of the documented inspection with traceable evidence for every assessable core task in both modes and explicit reasons for any unassessed task. Correctness/reachability failures remain reportable findings, not a reason to alter the frozen implementation. Task 4 requires actual verified study identity and source/SEG binding for full assessment; if independent sign-off cannot be obtained, record self-check and pending independent review separately, and label any finding provisional. If assets/identity cannot be verified, mark not assessable, do not silently substitute. No claim of independent clinical or human validation.

## Retained E3 evidence

The [task sheet](e3/participant-tasks.md), [reference key](e3/organizer-key.md) and [blank template](e3/results-template.csv) remain preparation materials. The final handover contains a separate retrospective evidence table and dated confirmations.

| Evidence | What it establishes |
| --- | --- |
| Preparation | The 13 December preflight records separate prepared copies for Coordinated and Tabular. All seven recorded hashes matched in both copies. The separate 13 December T7 preparation receipt records 51 combined checks and 42 passing focused tests, including the cohort drill-down and return check. These records establish preparation and software checks. The manual sequence of store use is unrecorded. |
| Manual captures and confirmations | The retained captures show selected real-case evidence, stale eligibility and an unavailable target, and two saved synthetic comparisons. The original synthetic captures show [disagreement at arrival 3](e3/synthetic-arrival3-disagreement.png) and [agreement after correction at arrival 4](e3/synthetic-arrival4-agreement.png), with the same issued forecast. The incomplete manual record and retrospective confirmations support a bounded structured inspection. |
| Automated presentation verification | The 19 December receipt records three passing replay-interface tests on Windows with Python 3.11.9, using checkout `8375859` and the frozen replay implementation. These tests cover equivalent clinical evidence across presentations, the stale and unavailable-target states, and retrieval of corrected synthetic comparisons. They do not establish the manual sequence or actual-case CT assessment in both modes. |
| Anatomy and illustrations | The manual CT capture shows the shared viewer at slice 252. The later automated illustration shows slice 251. These are distinct records. The capture does not establish a per-mode anatomy comparison. The [imaging audits](data-and-feasibility.md#historical-imaging-audit-and-local-recheck) document source/SEG availability and geometry separately. |

The initial verification launcher recorded three setup errors before application assertions. The later successful test receipts are separate. No human performance measurements or independent reference-case or anatomy sign-off were established.

In the retained handover, `01-walkthrough/` contains the preflight, prepared records, manual captures and confirmations, retrospective evidence table and illustration provenance. The corresponding automated receipts are in `04-test-results/e3/`, with the separate preparation-run receipts in `04-test-results/historical-t7/`. These originals include patient-linked or local metadata and are kept outside the public tree. [Supplementary access](README.md#access-to-retained-originals)
