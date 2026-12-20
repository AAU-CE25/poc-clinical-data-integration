# Virtual Human Twin research and evidence index

The patient workspace makes the evidence supporting a cutoff-specific patient representation explicit and reproducible. It binds the state to a source revision, cutoff and clock, applies an evidence policy, and preserves each issued forecast and later comparison with its provenance. Cohort replay applies the same rules across the roster and provides the workload for investigating selective and distributed computation.

## Local installation and launch

Follow the [bundled replay quickstart](../../README.md#run-the-bundled-replay). The project environment also supplies the dependencies for T7 and optional clinical and imaging workflows. Record the resolved versions and use `python -m pip check` with that interpreter when preparing a reproduction environment. T7 used Windows and Python 3.13.12.

In the app, **Evolution** shows an active state, an optional pinned reference and the evidence table, with a timeline in Coordinated mode. **Clinical evidence** exposes source records. **Models and outputs** issues or compares forecasts. **History and provenance** reopens saved records. **Cohort research** supports drill-down from a completed generation. The [standalone dashboard guide](../../Visuals/STANDALONE.md) covers publication, anatomy and I3LUNG routes.

Read the [architecture](architecture.md), [system contracts](system-contracts.md), [data and feasibility](data-and-feasibility.md) and [claim boundaries](limitations.md) for the state, storage, clock, eligibility and access requirements.

## Research questions and evidence

The [evaluation protocol](../../experiments/vht_replay/protocol.md) specifies the reference cases, eligibility, comparisons and measurement design.

| Investigation | Research question | Procedures, evidence and access |
| --- | --- | --- |
| **E1 · Reconstruction and immutable history** | How reliably can the system reconstruct a cutoff-specific state and preserve issued results as observations are revealed or revised? | The formal T7 evaluation used real and synthetic [reference cases](../../experiments/vht_replay/oracle.json), a [raw-source check](../../experiments/vht_replay/check_reference.py) and [the runner](../../experiments/vht_replay/run_t7.py). The [T7 guide](../../experiments/vht_replay/t7.md) records the findings and reproduction procedure using the tracked LUAD archive and frozen implementation. Detailed original records are held outside Git. |
| **E2 · Evidence policy and coverage** | How do timing, conflicts and recency rules affect forecast eligibility and later comparison across LUAD? | T7 evaluated the full roster and reconciled it against the pinned raw TSV. The [aggregate bundle](../../experiments/vht_replay/t7_aggregate_results/README.md) contains six tables, two figures, hashes and run provenance. Use the [T7 guide](../../experiments/vht_replay/t7.md) for raw reconciliation, denominators, exploratory analyses and reproduction. |
| **E3 · Coordinated visualization** | How does adding a coordinated timeline to an equivalent tabular interface support inspection of evolving states, outputs and evidence limitations? | The [archived walkthrough and software checks](handover-e3.md#retained-e3-evidence) distinguish prepared stores, retrospective inspection observations, and three automated presentation checks. The [blank template](e3/results-template.csv) records the planned inspection. The selected execution and imaging audit records are published in the evidence directory. |
| **E4 · Processing and communication** | When does selective or distributed replay improve elapsed time, and what communication and recovery costs arise? | The [archived E4 evidence](../../experiments/vht_replay/e4_results/README.md) records 240 matched Windows trials, Linux reference checks and five separate synthetic recovery cases. The [benchmark guide](../../experiments/vht_replay/e4.md) and [two-host setup](../../experiments/vht_replay/e4_hosts.md) describe reproduction. The [E4 protocol](handover-e4.md) distinguishes the original plan and the executed campaign. [T6 deployment and metrics](../../experiments/vht_replay/distributed.md) cover the earlier functional acceptance. |

Independent human reference-case and anatomy checks were not completed and are outside the final experimental requirements. The [historical verification procedure](independent-verification.md) and the [blank sign-off form](review-signoff.md) are retained for reference.

### E1/E2 supplementary evidence

The [supplementary E1/E2 evidence](../../experiments/vht_replay/t7_aggregate_results/README.md#supplementary-e1e2-evidence) includes two original aggregate tables, the E1 regression matrix, a sanitized summary of the 37 direct E1 checks, and four historical synthetic records from run-04. The [historical execution receipts](../../experiments/vht_replay/t7_aggregate_results/README.md#historical-execution-receipts) summarize the repeat, closeout and initial diagnostic-age discrepancy. The bundle records the [disclosure review and source conditions](../../experiments/vht_replay/t7_aggregate_results/README.md#aggregate-disclosure-and-source-conditions) for the two added tables.

The full historical manifests, source-row provenance, patient-linked matrices and records, and detailed regression logs remain in the retained E1/E2 handover. See [T7 evidence files and provenance](../../experiments/vht_replay/t7.md#evidence-files) for what a new run generates.

### Access to retained originals

The [published evidence index](evidence/README.md) provides selected formal runs, clinical and imaging audit originals, E3 preparation records and supporting software tests. Full historical runtime stores and raw imaging assets are not distributed. Additional source restoration or evidence retrieval may be necessary for a new run, subject to applicable data access conditions. Informal conversation excerpts and screenshots are not distributed as research evidence.

## Revision and reproduction reference

| Role | Revision or status |
| --- | --- |
| Experimental implementation freeze | `c2ecc315da8c6392692bf156704587ae478b1f12` |
| Formal T7 evaluator and aggregate bundle | `57ece4e63ba026122a446acad49e7fc89fb21587` |
| E3 protocol amendment | `cb4a966efb6ae4630cbaa987a907d3055d470f96` |
| Post-freeze RO-Crate exporter, tests and example | `98cc613f76de90659658f4b24e1d6ad370eda6ca` |
| Audited reproduction checkout and RO-Crate verification documentation | `7ac02d1079ba65cb81ea053f1167b8e170f7bdeb` |
| Measured E4 benchmark implementation | `d77d65d5aa8e8b7a6b234f55d05b4e8fe879d825` |
| Archived E4 evidence | `57136591b41e5074d5747282713114776c7fbf31` |
| Final submission revision | The submitted repository archive represents the final source revision. The exact revision will be recorded externally after merging. |

Use the [T7 reproduction guide](../../experiments/vht_replay/t7.md) for the pinned checkout, protected paths, SHA-256 checks and Windows newline convention. A source-only ZIP can supply application files. The T7 guard also needs the Git commits and tree objects.

## Supporting components and evidence

| Component | Documentation and evidence |
| --- | --- |
| Clinical integration | The [database guide](../../database/README.md), [interfaces and storage schemas](../../database/docs/overview.md) and [source metadata](../../metadata_export/README.md) cover the publication pipeline. The [clinical verification summary](data-and-feasibility.md#clinical-integration-receipts) distinguishes the original simulated-clinic receipts, the later readback and the isolated tests. The full publication store and original runtime inputs require separate restoration or access. |
| Anatomy and imaging | The [standalone guide](../../Visuals/STANDALONE.md) and [visualization documentation](../../Visuals/VISUALIZATION.md) describe the workflow. The [imaging verification summary](data-and-feasibility.md#historical-imaging-audit-and-local-recheck) distinguishes the historical four-study audit, 19 December local recheck and E3 CT context. |
| Computation and catalogue | Replay executes recorded-status persistence. The [survival integration](../../INTEGRATION.md) displays previously generated diagnosis-origin Cox estimates, with [archived evaluation and optional rebuild](../../ML/survival_demo/README.md) and [separate follow-up evaluation](../../ML/survival_demo/FOLLOWUP.md). The [model library](../../MODEL_LIBRARY.md) and [catalogue](../../ML/model_catalog.json) describe eleven further candidates with discovery, draft input validation and request preparation. These candidates have no connected execution adapters. I3LUNG displays a separate release's outputs when its archives are available. |
| RO-Crate extension | The [export guide](../../extensions/ro_crate/README.md), [synthetic example](../../extensions/ro_crate/example/) and [verification record](../../extensions/ro_crate/verification/README.md) cover packaging and validation of saved records after the experimental freeze. Real patient-derived crates and raw local validation reports require approved access. |

## Published supporting receipts

See the [published evidence index](evidence/README.md) and [claim-to-evidence map](evidence/CLAIM-EVIDENCE-MAP.md). These are later publication copies of retained historical records, not changes to the frozen implementation or execution dates.
