# Portable provenance for one VHT run

[export.py](export.py) exports a previously issued single-patient recorded-status persistence run from an [AnalysisStore](../../database/src/lakehouse_poc/vht_replay/records.py). It reads the saved request, state, policy, decision, output and comparisons without projecting a state, loading the cohort or running the model. The [example](example/) uses synthetic data. See [verification](verification/README.md) for the checks, results and limitations.

## Export

Run from the repository root in PowerShell. The CLI uses the checkout's replay modules and the Python standard library (project minimum Python 3.11, tested with 3.14.3). Replace `py -3.14` with the project interpreter if needed. Use a fresh directory under an existing parent outside the store.

```powershell
py -3.14 -B extensions/ro_crate/export.py --help
# For an existing store with this synthetic issuance, set $store to its root.
py -3.14 -B extensions/ro_crate/export.py $store synthetic-luad SYNTHETIC-01 5cefb99855f4cb3a35bc6570c3478d808f9ae0d04293556a3061c50cf717cdee ./export-synthetic
```

The arguments are the analysis root containing `runs/`, cohort ID, patient ID, full run ID and destination. Use the original run ID from the history or its filename without `.json`. The real cohort ID is `TCGA-LUAD`. Exporting includes **all saved comparisons for that run**, even those outside a current dashboard view. Treat real exports as patient-level data and keep them in authorized storage. No de-identification is performed.

To try the CLI without any local study data, copy just the example's original synthetic envelope into a temporary read-only input for this invocation. The resulting crate will have no evaluations because none were copied to this store.

```powershell
$example = Get-Content -Raw extensions/ro_crate/example/issued-run.json | ConvertFrom-Json
$store = Join-Path $env:TEMP ([guid]::NewGuid().ToString())
$dir = New-Item -ItemType Directory -Path (Join-Path $store $example.kind)
Copy-Item extensions/ro_crate/example/issued-run.json (Join-Path $dir.FullName "$($example.key).json")
$out = Join-Path $env:TEMP ([guid]::NewGuid().ToString())
py -3.14 -B extensions/ro_crate/export.py $store synthetic-luad SYNTHETIC-01 $example.key $out
```

## Validate

Install the [validator](https://rocrate-validator.readthedocs.io/en/latest/) separately. It may fetch the public JSON-LD context on first use. Both the crate and its files are validated locally.

```powershell
py -3.14 -m venv extensions/ro_crate/.venv
extensions/ro_crate/.venv/Scripts/python.exe -m pip install roc-validator==0.14.0
$env:PYTHONUTF8='1'
extensions\ro_crate\.venv\Scripts\rocrate-validator.exe validate --profile-identifier process-run-crate-0.5 --requirement-severity REQUIRED -v extensions/ro_crate/example
extensions\ro_crate\.venv\Scripts\rocrate-validator.exe validate --profile-identifier process-run-crate-0.5 --requirement-severity REQUIRED -v $out
```

The last command uses the temporary example above. For another export, supply its directory. Replace `REQUIRED` with `RECOMMENDED` to see the four outstanding recommendations. The latter returns exit code 1.

## Provenance mapping

[Leo et al. (2024)](https://doi.org/10.1371/journal.pone.0309210) describe several levels of retrospective provenance. The [Process Run Crate 0.5 profile](https://w3id.org/ro/wfrun/process/0.5) fits a single application invocation without a workflow definition. The validator implements this version over [RO-Crate 1.1](https://w3id.org/ro/crate/1.1).

| Crate entity or file | Meaning |
| --- | --- |
| `ro-crate-metadata.json` | JSON-LD descriptor conforms to RO-Crate 1.1. The root Dataset conforms to Process Run Crate 0.5, lists files in `hasPart` and mentions one CreateAction keyed by the original run ID. |
| `instrument` | SoftwareApplication with the saved model ID and software version. The project URL identifies the project. The request's artifact digest covers the newline-normalized execution module only. |
| `object` | `request.json` carries the complete request including model, build, input schema, preprocessing, resolved inputs, source IDs and fingerprint. `policy.json` holds the applied policy. `support.json` contains only the contributing issued observations in request order. |
| `result` | `output.json` contains the exact endpoint and issued output. The input and result files serialize originally in-memory values during export. |
| `issued-run.json` | Byte-for-byte original envelope linked by `about`. Its payload contains eligibility and the complete issued state including the selector, patient revision, source digest, visible rows, source references, status evidence and canonical identities. |
| `evaluation-<id>.json` | Each saved comparison has its own file linked by `about`. The evaluation scope, target rows or absence of a target, and agreement remain separate from the action's inputs and result. |
| `README.md` | Interpretation and clock notes travel with the crate. Each file listed by the root has a SHA-256 over its exported bytes. |

Clinical observation days and the event cutoff are diagnosis-relative. Only simulated replay has an arrival cutoff. A real recorded day cannot establish when a clinician knew the result. The original envelope's `dateCreated` is the recorded `created_at`. Only the root's `datePublished` records packaging time in UTC. Neither establishes execution boundaries. Re-export can change the export time and comparisons while preserving the original envelope.

## Boundaries

- Supports canonical schema 1 AnalysisStore runs of `recorded_status_persistence@1` for recorded LUAD or synthetic arrival replay. Excludes rejected requests, cohort generations, Cox outputs, imaging, full source archives and delivery streams.
- `get_run` checks the store envelope and requested identity. The exporter checks the original bytes and cross-record links and reads saved comparisons via `list_evaluations`. Missing or inconsistent records fail before writing. An absent evaluations directory means no saved comparisons. Use a quiescent store for a stable comparison set. Filesystem errors can leave a partial directory. Retry to a fresh destination.
- Use trusted records. Digests detect inconsistencies and do not authenticate the source. Raw source completeness, correctness of the original computation and reproducibility on another platform require separate verification. The crate conveys no additional data permissions.

## Semester report handover

Describe this as a post-freeze engineering extension alongside the provenance architecture. It supports RQ1 by making a cutoff-specific issuance and its later comparisons inspectable outside the application. The evidence policy, observation age and target scope also make individual RQ2 cases auditable. In the synthetic example, the day-20 target changes from `with_tumor` at arrival 3 to `tumor_free` at arrival 4 while the original day-10 output stays `tumor_free`. The software checks demonstrate profile conformance at REQUIRED level and correspondence with saved records in the tested cases. They provide no independent human review, cross-tool re-execution, clinical validation, usability result or scaling measurement. Keep E1–E4 and the research questions unchanged.
