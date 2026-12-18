# Architecture

```mermaid
flowchart LR
    TSV["Frozen LUAD TSV or simulated deliveries"] --> History["Versioned patient history"]
    History --> Projector["Cutoff projection and eligibility"]
    Projector --> UI["Patient workspace and cohort drill-down"]
    Projector --> Issue["Explicit persistence issuance"]
    Issue --> Store[("Immutable issued runs and saved evaluations")]
    History --> Compare["First usable later label in comparison scope"]
    Store --> Compare
    Compare --> Store
    History --> Coordinator["Cohort coordinator"]
    Coordinator --> Kernel["Shared replay kernel · local or HTTP"]
    Kernel --> Coordinator
    Coordinator --> Generation[("Complete cohort generations")]
    Generation --> UI
    Context["Lakehouse publications, imaging, archived Cox and I3LUNG"] --> UI
```

| Component | Responsibility |
| --- | --- |
| [Observations](../../database/src/lakehouse_poc/vht_replay/observations.py) and [state](../../database/src/lakehouse_poc/vht_replay/state.py) | Normalize a pinned source, reconstruct a patient selector, retain original IDs and distinguish missing, incompatible and conflicting evidence. |
| [Execution](../../database/src/lakehouse_poc/vht_replay/execution.py) and [records](../../database/src/lakehouse_poc/vht_replay/records.py) | Resolve eligibility, verify the versioned request, execute the one baseline and save immutable issue and comparison payloads. Stage source evidence and use single-writer atomic file publication. |
| [Cohort kernel](../../database/src/lakehouse_poc/vht_replay/cohort.py), [coordinator](../../database/src/lakehouse_poc/vht_replay/coordinator.py) and [worker](../../database/src/lakehouse_poc/vht_replay/worker.py) | Reuse unchanged patient results for a compatible base, process affected histories, validate replies and publish only a complete generation. Sequential, process-pool and HTTP paths use the same kernel. Workers compute and return records. The coordinator owns publication. |
| [App entry](../../Visuals/vht_app.py), [patient workflow](../../Visuals/vht_replay_view.py) and [cohort workflow](../../Visuals/vht_cohort_view.py) | Bind the active patient, selector, policy and presentation. Link state, evidence, current computation and history without repeating actions in multiple sections. |
| [Standalone dashboard guide](../../Visuals/STANDALONE.md) and [model library](../../MODEL_LIBRARY.md) | Existing clinical publications and linked imaging are retrospective context. The archived diagnosis-origin Cox output and I3LUNG publication outputs retain their own identities and interpretation. Catalogue request preparation is distinct from execution. |

## Workspace and information scope

The patient workspace is organized around a single selected provider and patient. **Evolution** compares the active state with an optional pinned reference. The coordinated mode adds the interactive clinical timeline to the same evidence table and controls. **Clinical evidence** shows detailed source fields. **Models and outputs** owns issuance and explicit comparison. **History and provenance** supports read-only inspection. **Anatomy and imaging** keeps the selected study in its own acquisition context. Navigation preserves compatible state and run selection.

Cutoff-restricted replay presents the applicable prefix and compatible run history. Moving back hides future evidence, future runs, comparisons and pinned states. A researcher explicitly enters retrospective review to browse wider context, and returns to the validated prior selector. Cohort research retains its generation context while a case drill-down opens restricted patient replay. The real replay reconstructs event order from a frozen TSV independently of the lakehouse publication timestamp. [Contracts](system-contracts.md)

The individual workspace exposes how eligibility decisions change as observations become older, appear or are corrected. Cohort summaries measure how often those cases occur and link back to the individual evidence. Persistence has no fitted parameters, so replay can isolate how evidence and policy change issuance and comparison. Clinical publications and archived model outputs retain their own source identities. Imaging remains examination-specific because measurement comparability, lesion correspondence and alignment to clinical event time require separate evidence.

The projector and execution contract are independent of visualization and transport. Distributed workers process the existing cohort calculation, which keeps the workload and result semantics comparable across execution modes.
