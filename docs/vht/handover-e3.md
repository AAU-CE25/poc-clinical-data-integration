# E3 organizer handover · T8 pending

The test compares **Coordinated** and **Tabular** presentations of the same replay. Coordinated adds the interactive clinical timeline to the evidence table and controls. Both modes use the same source, evidence, actions, settings, record identities and scoring.

The [organizer key](e3/organizer-key.md) is approved for the research group's repository. The [protocol](../../experiments/vht_replay/protocol.md) also contains answers. Give participants only the [neutral task sheet](e3/participant-tasks.md) as a standalone document. Account for prior answer exposure when selecting participants and cases.

## Preflight checklist

- [ ] Confirm the frozen app, archive hash, app runtime and local loopback launch. Use the same browser, viewport, display scale and starting setup across conditions. Record deviations.
- [ ] Pin the case set, session design, presentation/task order, scoring and timing rules before recruitment. Confirm suitable participants and the group's consent and anonymous-data handling arrangements.
- [ ] Obtain or regenerate the prepared records below. Reopen them in a fresh session and record full run and evaluation IDs, file hashes, the frozen revision and archive SHA-256. Establish the data and setup equivalence before scoring.
- [ ] Independently verify the exact anatomy task, assets and key. Fix the viewer layout, selected CT source, SEG, displayed role and starting cursor, and record those settings for both modes. Keep both sessions in the replay provider.
- [ ] Pilot navigation and instructions without collecting formal results. Agree how to handle unavailable assets, incomplete tasks, interruptions and deviations. Archive the final task sheet, key and design version. Prior software walkthroughs are software checks.

## Prepare portable records

Use the immutable stores from a completed [T7 run](../../experiments/vht_replay/t7.md) or an approved exact copy. Use a fresh output directory for each participant/session condition so comparison writes stay isolated. The paths in this example are relative to the repository root.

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

The real comparison is left to the participant's explicit action. The prepared real run is the original day-31 issuance. The synthetic store includes the day-10 arrival-1 issuance and both day-20 comparisons at arrivals 3 and 4. Preserve portable stores without rewriting timestamps or IDs. If preparing through the app instead, issue once in **Models and outputs** at the established issue scope, then save only the specified synthetic comparisons after advancing. Record the generated file hashes and IDs before copying. Use the same prepared bytes for both arms. Confirm expected payloads against the [organizer key](e3/organizer-key.md).

## Start each task from the specified state

Use **Patient workspace → Patient replay**. Select **Replay collection**, choose the explicit case, set **Presentation**, then check the clinical day, policy, section and information scope.

| Task | Starting state and organizer checks |
| --- | --- |
| 1 · Evidence and endpoint | **Evolution**, TCGA-05-5420, clinical day 31, **No age limit**, cutoff-restricted. The one prepared day-31 run is available under **Models and outputs → Issued run**. **Clinical evidence** supplies the detailed source fields. |
| 2 · Stale evidence and comparison | Same patient and prepared day-31 run. Start at day 365, **Maximum age 180 days**, cutoff-restricted, **Evolution**. The participant opens **Models and outputs**, selects the day-31 run and explicitly uses **Compare with later evidence** at the active scope. |
| 3 · Synthetic revision | **Synthetic fixture**, SYNTHETIC-01, day 20, arrival 4, **No age limit**, cutoff-restricted. Start at **History and provenance**. The participant selects **Issued run** and reopens the two saved evaluations under **Comparison scope**. |
| 4 · Study context | Provisional TCGA-50-5072, day 0, **No age limit**. Open **Anatomy and imaging**, explicitly enter retrospective review and select the CT of 2000-02-11 under **Imaging study**. Select the same verified source series, SEG, layout and initial cursor in both modes. Keep replay active and avoid **Open selected publication** for the scored task. [Anatomy verification](independent-verification.md#anatomy-and-study-binding) |

Task 4 is a reference task for contextual interpretation. It uses the anatomy section, where the clinical timeline does not directly change the task interface. Report it separately from timeline-sensitive tasks and investigate any order or carry-over effect before interpreting differences.

## Design against learning and carry-over

Keep the four task categories and starting actions. Where feasible, independently verify a comparable case set B before recruitment, with the recorded cases as set A. Match the available facts, age/arrival logic, actions, required screen changes and approximate difficulty. Record the exact case selectors and scoring key for each. Balance the four sequences across participants.

| Sequence | First block | Second block |
| --- | --- | --- |
| 1 | Coordinated A | Tabular B |
| 2 | Tabular A | Coordinated B |
| 3 | Coordinated B | Tabular A |
| 4 | Tabular B | Coordinated A |

Balance task order where feasible and keep the two related real tasks in the same order within a block. Reset each starting scope. If only the approved cases are available, document that repeated answers can reveal the outcome. Prefer assigning each participant to a single mode with balanced assignments if recruitment supports that design. If using a same-case crossover, counterbalance mode order, provide no answer feedback, record period and analyze first exposures separately. Report residual learning and small-sample limitations. Choose and document the scheme before recruitment.

## Capture and report

Use one row per anonymous participant × task × block in the [blank CSV](e3/results-template.csv). Start timing when the prepared state and prompt are visible. Stop at the submitted answer, recording any interruption or time limit. Collect confidence on a 1–5 scale after the answer. Record incomplete or unavailable tasks explicitly and keep raw responses separate from adjudicated scores. The organizer applies the key after collection, scoring one point only when every required fact is correct, and records the error type. Avoid storing identifying details in free text.

For matched observations, report per-task counts and paired differences where the design supports them, with mode order and case-set breakdowns. Summarize time and confidence descriptively and include interpretation errors and incomplete cases. Keep task 4 separate in any timeline-specific aggregate. If peers are unavailable, obtain two independent structured walkthroughs using both modes and record task reachability, ambiguity and defects. This supports a formative report, with comparative human effectiveness unresolved.

Deliver the pinned protocol and case/setup bundle, asset and reference sign-off, anonymous raw sheet, scored sheet, method/order record, descriptive tables and an interpretation section. The unresolved dependencies are independent anatomy and reference review, teammate access to the exact study and prepared stores, peer availability and a predeclared case/order design. Keep the implementation frozen.
