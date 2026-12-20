# Exploring Evolving Patient Representations for Virtual Human Twins

**Interactive reconstruction and distributed replay of lung cancer records**

MSc Computer Engineering semester project at Aalborg University, Big Data Engineering in Practice.

The research workspace reconstructs what the recorded evidence supports for a patient at a selected clinical cutoff. Researchers can inspect the supporting observations, compare states and evidence policies, issue a traceable recorded-status persistence forecast, and revisit the original output after later evidence appears. The same reconstruction runs across the LUAD cohort, where selective and distributed replay investigate the cost of rebuilding patient states.

Clinical lakehouse publications, study-specific anatomy, archived diagnosis-origin survival estimates and a computational model catalogue provide supporting context. The prototype is for research use. Clinical validation and deployment are outside its scope.

## Run the bundled replay

From the repository root in PowerShell, using an installed Python release such as 3.13:

```powershell
py -3.13 -m venv .venv
Push-Location Visuals
& ..\.venv\Scripts\python.exe -m pip install -r requirements.txt
Pop-Location
$env:VHT_REPLAY_ROOT = Join-Path $PWD ('data/vht-demo-' + [guid]::NewGuid().ToString('N'))
& .\.venv\Scripts\python.exe -m streamlit run Visuals/vht_app.py --server.address 127.0.0.1
```

Install [the viewer requirements](Visuals/requirements.txt) from `Visuals` because `-e ../database` resolves relative to that directory. With a working project environment, reuse its interpreter for the launch. The optional replay-root setting keeps new demo records in a fresh local store.

Open <http://127.0.0.1:8501> or the URL printed by Streamlit. Go to **Patient workspace → Patient replay**. Under **Replay collection**, choose **TCGA-LUAD records** and select a patient, or choose **Synthetic fixture** to explore simulated arrivals and corrections. Open **Evolution** to change the cutoff and inspect the evidence, **Models and outputs** to issue an eligible forecast, or **History and provenance** to inspect saved runs. **Cohort research** opens roster-level replay.

The bundled LUAD archive and synthetic fixture support this workflow without a clinical publication store or imaging download. The full clinical workflow needs a local lakehouse publication, anatomy needs the corresponding DICOM and prepared surfaces, and I3LUNG uses a separate release. The archived survival export is tracked and can be published to a prepared lakehouse. The catalogue can be browsed without those assets. [Data and setup requirements](docs/vht/data-and-feasibility.md) · [Standalone dashboard guide](Visuals/STANDALONE.md)

## Documentation and reproduction

- [Research and evidence index](docs/vht/README.md) for architecture, contracts, E1–E4, evidence access and limitations.
- [T7 reproduction guide](experiments/vht_replay/t7.md) and [E1/E2 aggregate evidence](experiments/vht_replay/t7_aggregate_results/README.md) for the frozen replay evaluation. The identity guard requires Git history containing the implementation freeze.
- [E4 benchmark](experiments/vht_replay/e4.md) and [archived verification](experiments/vht_replay/e4_results/README.md) for all 240 Windows trials, the Linux reference check and the separate recovery cases.
- [Clinical and survival integration](INTEGRATION.md), [computational model library](MODEL_LIBRARY.md) and [database guide](database/README.md) for supporting workflows.
- [RO-Crate exporter](extensions/ro_crate/README.md) for the post-freeze packaging of previously saved runs.

- [Published supporting evidence](docs/vht/evidence/README.md) and [claim-to-evidence map](docs/vht/evidence/CLAIM-EVIDENCE-MAP.md) for selected formal execution, walkthrough, clinical, imaging and software receipts.
- [Data sources and permitted use](DATA_SOURCES_AND_USE.md) for attribution and publication conditions.
