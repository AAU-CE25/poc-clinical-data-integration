# Export verification · 16 December 2026

The recorded checks used Windows, PowerShell and Python 3.14.3. The post-freeze exporter, tests and example are in `98cc613f76de90659658f4b24e1d6ad370eda6ca`. The recorded verification is in `7ac02d1079ba65cb81ea053f1167b8e170f7bdeb`. These are software checks outside E1–E4.

## Persisted sources and validation

The two exports used an existing local analysis store. The synthetic issue had three saved comparisons and the LUAD issue had five. The SHA-256 and modification time of each of the 28 source files matched before and after generation. The test helper `assert_crate` checked both packages against reopened runs and evaluations, including original envelope bytes, patient scope, policy, output, file contents and graph references. Only the synthetic example is tracked.

[Validation evidence](validation.json) contains the validation settings (excluding host-specific paths), counts, issue IDs and messages, metadata hashes and original JSON report hashes. The historical working directory was ignored `data/ro-crate-checks/`. The real export and raw reports are outside the tracked repository and require approved access. The example's metadata SHA-256 is `0aced77e5520704762ae2b813a1331cc00374a337110fda9c60815073562a1bf`. The tracked example preserves line endings via [Git attributes](../.gitattributes).

| Package | REQUIRED | Through RECOMMENDED | Skips |
| --- | --- | --- | --- |
| [Synthetic](../example/) | 42/42, exit 0 | 95/99, exit 1 | 0 |
| Local LUAD | 42/42, exit 0 | 95/99, exit 1 | 0 |
| Synthetic copy without `instrument` | 41/42, exit 1 | Not run | 0 |

Both packages satisfy the tested mandatory rules of Process Run Crate 0.5 and inherited RO-Crate 1.1. Four recommendations remain unmet per package. The execution agent and end time are unavailable. The crate author and organization publisher were not established. No identities or timestamps were inferred. The negative control failed the expected process-specific check `process-run-crate-0.5_1.1`. A preliminary validation encountered a transient remote disconnect retrieving the JSON-LD context. Retrying succeeded with all checks enabled at the stated levels.

### Commands

From the repository root, use the isolated [validator environment](../README.md#validate) with `roc-validator==0.14.0`. These commands use a fresh report directory. The negative control uses the project interpreter from the [setup guide](../../../README.md#run-the-bundled-replay). The recorded checks validated the package and its files with inheritance enabled.

```powershell
$env:PYTHONUTF8='1'
$checkRoot = Join-Path $PWD ('data/ro-crate-checks-' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $checkRoot | Out-Null
$validator = '.\extensions\ro_crate\.venv\Scripts\rocrate-validator.exe'
& $validator validate --profile-identifier process-run-crate-0.5 --requirement-severity REQUIRED -f json -o (Join-Path $checkRoot 'synthetic-REQUIRED.json') extensions/ro_crate/example
& $validator validate --profile-identifier process-run-crate-0.5 --requirement-severity RECOMMENDED -f json -o (Join-Path $checkRoot 'synthetic-RECOMMENDED.json') extensions/ro_crate/example
$negativeCrate = Join-Path $checkRoot 'no-instrument'
@'
import json
import shutil
import sys
from pathlib import Path
copy = Path(shutil.copytree('extensions/ro_crate/example', sys.argv[1]))
metadata = copy / 'ro-crate-metadata.json'
doc = json.loads(metadata.read_bytes())
action, = [e for e in doc['@graph'] if e['@type'] == 'CreateAction']
del action['instrument']
metadata.write_text(json.dumps(doc), encoding='utf-8')
'@ | .\.venv\Scripts\python.exe -B - $negativeCrate
& $validator validate --profile-identifier process-run-crate-0.5 --requirement-severity REQUIRED -f json -o (Join-Path $checkRoot 'negative.json') $negativeCrate
```

For an authorized copy of the real crate, repeat the first two validation invocations with its directory in place of the synthetic example and fresh output names.

The [portable CLI example](../README.md) using just the persisted envelope also passed 42/42 REQUIRED checks with zero skips.

## Tests and frozen identity

The existing project virtual environment provided the regression dependencies. The CLI has no validator dependency.

```powershell
.\.venv\Scripts\python.exe -B -c "import sys,json; sys.path.insert(0,'experiments/vht_replay'); import run_t7; print(json.dumps(run_t7.frozen_identity('c2ecc315da8c6392692bf156704587ae478b1f12'),indent=2))"
.\.venv\Scripts\python.exe -B -m pytest -q -ra -p no:cacheprovider extensions/ro_crate/tests
.\.venv\Scripts\python.exe -B -m pytest -q -ra -p no:cacheprovider database/tests/vht_replay experiments/vht_replay/test_frozen_identity.py
.\.venv\Scripts\python.exe -B -m pytest -q -ra -p no:cacheprovider Visuals/tests database/tests
```

| Scope | Final result | Warnings and skips |
| --- | --- | --- |
| Extension | 15 passed in 1.77 s | 0 warnings, 0 skips |
| Replay, persistence and guard | 58 passed in 19.74 s | 0 warnings, 0 skips |
| Visuals and database, including replay | 400 passed and 7 subtests passed in 107.35 s | 5,548 deprecation warnings, 0 skips |

All final suites had zero failures and errors. Counts overlap. The broad suite initially returned 374 passed, 7 failed, 18 errors, 1 skip, 7 subtests passed and 5,546 warnings in 111.04 s. The separate worktree lacked ignored LUAD CSVs, reference and generated imaging files, and optional I3LUNG archives. After copying and hash-checking 115 existing inputs into fresh ignored paths under `Visuals/data`, the unchanged suite passed. Warnings concerned scikit-image assigning NumPy array shapes and use of the deprecated DeltaTable PyArrow engine. No warnings were suppressed.

The synthetic oracle uses one revision with changing arrival scope. A second check issues from a three-delivery prefix and again after the fourth delivery corrects the supporting row. This changes the revision, support and new output. Exporting the earlier run before and after that correction yields the same issued bytes. LUAD tests use the pinned archive, compare matched and absent targets and check a two-row support set. Additional tests cover malformed or mismatched sources, destination safety and CLI export without a history.

The existing `frozen_identity` check passed before and after implementation for `c2ecc315da8c6392692bf156704587ae478b1f12`. The replay tree remained `ce3e3600de67445c2360b99ee7a861480f300cf7` and the Visuals tree remained `cc331dbc75e34840d788d414a3e26a76e91cd20b`. This check covers the guard's declared paths and Git state. It does not attest ignored runtime assets, the interpreter or all dependencies. No formal experiment was rerun.
