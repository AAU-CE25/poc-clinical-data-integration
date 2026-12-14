# Virtual Human Twin research handover

MSc Computer Engineering · Big Data Engineering in Practice · Aalborg University

Submission deadline **21 December 2026**

The application reconstructs what the recorded evidence supports for a patient at a selected clinical day. A researcher can inspect the supporting records, change the evidence policy, issue a traceable next-record forecast and compare it with subsequent evidence. The frozen implementation is `c2ecc315da8c6392692bf156704587ae478b1f12`.

| Start here | Use it for |
| --- | --- |
| [Development status and T7 results](development-status.md) | Verified findings, evidence locations and what remains |
| [Research direction and literature](research-direction.md) | Research questions, design choices and references |
| [Architecture](architecture.md) and [system contracts](system-contracts.md) | Component responsibilities, bindings and invariants |
| [Data, feasibility and dependency inventory](data-and-feasibility.md) | Source paths, acquisition, transfer and verification |
| [Evaluation plan](evaluation-plan.md) and [limitations](limitations.md) | Experiment definitions and interpretation |
| [Independent verification](independent-verification.md) | Reviewer procedure and blank sign-off |
| [E3 handover](handover-e3.md) and [E4 handover](handover-e4.md) | Solo evaluator setup / benchmark design, preflight and deliverables |
| [Report revision plan](report-revision-plan.md) | What to revise now and what depends on E3/E4 |
| [Optional SafeHouse path](partner-summary.md) | Questions to resolve with the partner before implementation |

## Local installation and launch

Use the evaluation branch with the frozen revision and its ancestry present locally. A shallow checkout missing that ancestry needs more Git history. Windows with Python 3.13.12 was used for T7. Keep a working environment if available. For a fresh one, run from the repository root in PowerShell.

```powershell
py -3.13 -m venv .venv
Push-Location Visuals
& ../.venv/Scripts/python.exe -m pip install -r requirements.txt
Pop-Location
& .venv/Scripts/python.exe -m pip check
```

The working directory `Visuals` is required for the editable `../database` reference in [requirements.txt](../../Visuals/requirements.txt). The full environment supplies Streamlit, replay, plotting, DICOM and lakehouse modules. Requirements are compatible ranges, with a specific IDC index version. Record the resolved versions for each study. A fresh clinical replay uses the tracked archive and generates its own run records under the selected ignored root.

```powershell
$env:VHT_REPLAY_ROOT = Join-Path $PWD ('data/vht-review-' + [guid]::NewGuid().ToString('N'))
& .venv/Scripts/python.exe -B -m streamlit run Visuals/vht_app.py --server.address 127.0.0.1
```

Open **Patient workspace → Patient replay**, choose **Replay collection**, and explicitly select the patient for LUAD. Fresh real replay opens **Overview**. **Evolution** holds the timeline or table and state comparison. **Clinical evidence** exposes source records. **Models and outputs** issues or compares forecasts. **History and provenance** reopens saved records. **Cohort research** runs the full-roster workflow and opens scoped patient drill-down. See the [standalone dashboard guide](../../Visuals/STANDALONE.md) for additional routes and prepared inputs.

Run [the T7 reproduction commands](../../experiments/vht_replay/t7.md) for a fresh evidence package. A teammate can reproduce E1/E2 from the tracked archive and installed environment. An original run manifest or historical store requires authorized transfer if the teammate needs to compare with the original bytes. E3 is a solo evaluator walkthrough. Its anatomy task needs the exact additional assets; record independent anatomy verification separately as signed or pending. The [E4 runner](../../experiments/vht_replay/e4.md) supports a local control and a [physical two-host campaign](../../experiments/vht_replay/e4_hosts.md). Local pilot results do not establish two-host performance.

## Outstanding research decisions

- Agree how the team will access authorized evidence and the prepared anatomy assets.
- Confirm independent reviewers for the reference cases and anatomy. Pin the solo E3 case/order design, verify the assets and document any pending independent sign-off. Confirm E4 host access and the benchmark grid before any formal timing.
- Agree which report sections can proceed from the verified T7 results. Leave E3 observations and physical two-host performance open until measured.
