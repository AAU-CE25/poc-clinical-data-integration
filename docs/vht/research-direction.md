# Research direction

**Working title** · *Exploring Evolving Patient Representations for Virtual Human Twins: Interactive Reconstruction and Distributed Replay of Lung Cancer Records*

Clinical events, imaging studies and archived model outputs can share a patient identifier while using distinct clocks and sources. The research problem is to make the evidence supporting a cutoff-specific patient representation explicit, reproducible and usable in an interactive workflow. The principal contribution is a shared definition of patient state bound to source revision, cutoff and clock, with evidence-policy-controlled computation and immutable provenance. The cohort view supports inspection of how relevant these cases are across the roster. Distributed processing evaluates the engineering cost of rebuilding those states.

| RQ | Question | Evidence |
| --- | --- | --- |
| RQ1 | How reliably can the system reconstruct a cutoff-specific representation and preserve issued results as observations are revealed or revised? | E1 real and synthetic references, provenance, scope, retry and canonical equality |
| RQ2 | How do evidence timing, conflicts and recency rules affect eligibility and later comparison across LUAD? | E2 full-roster policy pairs, blockers, matching, first-usable-day arm and raw audit |
| RQ3 | How do coordinated visualizations support the inspection and interpretation of evolving patient states, computational outputs and limitations in the available evidence compared with an equivalent tabular interface? | E3 single-evaluator matched walkthrough; task support, reference correctness, visibility, action paths and ambiguity/defect evidence |
| RQ4 | When do selective and distributed replay improve elapsed time, and what communication and recovery costs arise? | E4 workload grid, canonical equality, timing, bytes and failure evidence |

## Design choices

- The interactive environment uses reproducible reconstruction as its core. The executable persistence rule makes the consequences of changing an evidence policy visible at patient and cohort scales. It has no fitted parameters and its endpoint is the next usable recorded tumor status.
- A cohort-only approach would measure documentation coverage but would leave less room to inspect evolving individual evidence. A broader model platform would require compatibility and validation work beyond this scope. The model catalogue and archived diagnosis-origin Cox curve remain supporting components.
- A serial anatomy-first project would need independently established cross-examination measurement comparability, lesion correspondence and links to the clinical clock. The available studies support examination-specific context and independently verifiable source/annotation joins.
- The existing publication and storage architecture provides supporting provenance and data access. The shared projector and execution contract are independent of visualization and transport. Distributed replay uses the existing cohort calculation as the measured workload. [Architecture](architecture.md)

## Literature used in the report

| Reference | Role in the argument |
| --- | --- |
| Kwon et al., *DPVis: Visual Analytics With Hidden Markov Models for Disease Progression Pathways*, IEEE TVCG 27(9), 2021 | Coordinated patient, state and cohort exploration. Its latent states differ from this project's recorded status evidence. [DOI](https://doi.org/10.1109/TVCG.2020.2985689) |
| Wongsuphasawat et al., *LifeFlow: Visualizing an Overview of Event Sequences*, CHI 2011 | Overview and drill-down for irregular event sequences. [DOI](https://doi.org/10.1145/1978942.1979196) |
| Gschwandtner et al., *CareCruiser: Exploring and Visualizing Plans, Events, and Effects Interactively*, PacificVis 2011 | Distinct timing anchors and coordinated views for clinical exploration. [DOI](https://doi.org/10.1109/PACIFICVIS.2011.5742371) |
| Sanz Leon et al., *The Virtual Brain: a simulator of primate brain network dynamics*, Frontiers in Neuroinformatics 7:10, 2013 | Integrative simulation environment and reproducibility precedent in a different domain. [DOI](https://doi.org/10.3389/fninf.2013.00010) |
| Kapteyn et al., *TumorTwin: a Python framework for patient-specific digital twins in oncology*, BMC Medical Informatics and Decision Making 26:237, 2026 | Image-based updating and held-out comparisons. The data and endpoints differ from this replay. [Publisher](https://link.springer.com/article/10.1186/s12911-026-03520-2) |
| Leo et al., *Recording provenance of workflow runs with RO-Crate*, PLOS ONE 19(9), e0309210, 2024 | Provenance vocabulary for data, execution and outputs. The replay uses its own versioned records. [DOI](https://doi.org/10.1371/journal.pone.0309210) |
| Gao et al., *Computer-Assisted Quantitative Evaluation of Therapeutic Responses for Lymphoma Using Serial PET/CT Imaging*, Academic Radiology, 2010 | Why serial imaging comparison needs alignment and measurement evidence. [DOI](https://doi.org/10.1016/j.acra.2009.10.026) |
| EDITH Consortium, *Roadmap for the European Virtual Human Twin*, 2025, and European Commission, LUMINA grant 101307307 | Programme context and planned services. Use specific published capabilities for comparisons. [EDITH](https://doi.org/10.5281/zenodo.14769224) · [LUMINA](https://doi.org/10.3030/101307307) |

These are precedents for specific design elements. The contribution asserted here is the implemented and evaluated workflow on bounded data and tasks. A field-wide novelty or clinical utility claim would require further evidence.
