# Distributed replay deployment and acceptance

The desktop runs Streamlit, the coordinator, and the analysis record directory. Each HTTP worker runs the shared replay kernel with Python 3.11 or newer and the standard library. The worker bundle needs no package installation. Use the same supported Python release on both hosts for comparable measurements. The local software checks used Windows and Python 3.14.3.

This guide covers deployment, T6 functional acceptance and the metrics emitted by the replay implementation. The [E4 benchmark protocol and evidence status](../../docs/vht/handover-e4.md) records the formal experiment described in the report and the outstanding evidence handover.

## Desktop setup

Run these commands from the repository root in PowerShell. For each new or repeated application preflight, create one fresh ignored analysis root and share it between the coordinator and Streamlit. A completed generation can be reused by its specification and input, so reusing a root may bypass the execution path being checked. Retain all earlier roots as evidence. An intentional retry of an incomplete job uses its original root after the failed attempt has been preserved.

```powershell
$env:PYTHONPATH = Join-Path $PWD 'database\src'
$env:VHT_REPLAY_ROOT = Join-Path $PWD ('data\vht-distributed-preflight-' + [guid]::NewGuid().ToString('N'))
Write-Output $env:VHT_REPLAY_ROOT
.\.venv\Scripts\python.exe --version
.\.venv\Scripts\python.exe -B -m lakehouse_poc.vht_replay.coordinator
```

In another desktop shell, use the exact root printed by the coordinator shell and launch the app.

```powershell
$env:PYTHONPATH = Join-Path $PWD 'database\src'
$env:VHT_REPLAY_ROOT = Read-Host 'Paste the fresh analysis root printed by the coordinator shell'
.\.venv\Scripts\python.exe -B -m streamlit run Visuals/vht_app.py --server.address 127.0.0.1
```

For a local HTTP control, start each worker in a separate desktop shell from the root, with the same `PYTHONPATH`.

```powershell
# Shell 1
.\.venv\Scripts\python.exe -B -m lakehouse_poc.vht_replay.worker --port 8765 --host-alias host-a --worker-alias local-1
# Shell 2
.\.venv\Scripts\python.exe -B -m lakehouse_poc.vht_replay.worker --port 8766 --host-alias host-a --worker-alias local-2
```

Set `$env:VHT_REPLAY_SAME_HOST_WORKERS = 'http://127.0.0.1:8765,http://127.0.0.1:8766'` in the Streamlit shell before launching it. The same-host HTTP option will appear under **Execution mode**. The coordinator reads the selected configuration from each persisted request.

## Prepare the laptop

Verify that the worker modules match the pinned implementation, then package the explicit file list below. Record the source revision, file hashes and ZIP SHA-256. Copy the ZIP to the laptop using the approved local transfer method and confirm the transferred hash before extracting.

```powershell
$workerStage = Join-Path $PWD ('data\vht-worker-' + [guid]::NewGuid().ToString('N'))
$workerPackage = Join-Path $workerStage 'lakehouse_poc'
$workerReplay = Join-Path $workerPackage 'vht_replay'
New-Item -ItemType Directory -Path $workerReplay | Out-Null
Copy-Item -LiteralPath 'database\src\lakehouse_poc\__init__.py' -Destination $workerPackage
$workerFiles = '__init__.py','identity.py','observations.py','state.py','execution.py','records.py','cohort.py','worker.py'
foreach ($workerFile in $workerFiles) {
    Copy-Item -LiteralPath (Join-Path 'database\src\lakehouse_poc\vht_replay' $workerFile) -Destination $workerReplay
}
$workerZip = Join-Path $workerStage 'vht-worker.zip'
Compress-Archive -LiteralPath $workerPackage -DestinationPath $workerZip
Get-FileHash -LiteralPath $workerZip -Algorithm SHA256
```

On the laptop, verify the transferred ZIP hash against the desktop's output. Expand into a new directory and create the environment. The example uses Python 3.14 to match the tested desktop.

```powershell
$workerZip = Join-Path $env:USERPROFILE 'Downloads\vht-worker.zip'
Get-FileHash -LiteralPath $workerZip -Algorithm SHA256
py --list
$workerHome = Join-Path $env:LOCALAPPDATA ('VHT-T6-worker-' + [guid]::NewGuid().ToString('N'))
Expand-Archive -LiteralPath $workerZip -DestinationPath $workerHome
Set-Location $workerHome
py -3.14 -m venv --without-pip .venv
.\.venv\Scripts\python.exe --version
$env:PYTHONPATH = $workerHome
```

On both machines, identify the RFC 1918 IPv4 address of the interface on the same trusted private network.

```powershell
Get-NetConnectionProfile | Select-Object Name, InterfaceAlias, NetworkCategory
Get-NetIPAddress -AddressFamily IPv4 | Select-Object InterfaceAlias, IPAddress, PrefixLength
```

In the laptop worker shell, enter the actual addresses when prompted and run the worker. Host B listens only on its selected address. Its source-address allowlist contains Host A.

```powershell
$hostA = Read-Host 'Desktop private IPv4 address'
$hostB = Read-Host 'Laptop private IPv4 address'
.\.venv\Scripts\python.exe -B -m lakehouse_poc.vht_replay.worker --bind $hostB --port 8765 --host-alias host-b --worker-alias remote-1 --allow-coordinator $hostA --timeout 10
```

If Host A cannot reach the worker and Windows Firewall requires an inbound rule, run this on Host B in an elevated PowerShell. Use the same two addresses and keep Windows Firewall enabled. The rule applies only on the Private profile.

```powershell
$hostA = Read-Host 'Desktop private IPv4 address'
$hostB = Read-Host 'Laptop private IPv4 address'
New-NetFirewallRule -Name 'VHT-T6-Worker-8765' -DisplayName 'VHT T6 worker from desktop' -Direction Inbound -Action Allow -Profile Private -Protocol TCP -LocalAddress $hostB -LocalPort 8765 -RemoteAddress $hostA
```

## Check two-host execution

On Host A, keep `local-1` running on loopback. From another desktop shell, verify TCP reachability and both readiness responses.

```powershell
$env:PYTHONPATH = Join-Path $PWD 'database\src'
$hostB = Read-Host 'Laptop private IPv4 address'
$remoteWorker = "http://${hostB}:8765"
Test-NetConnection -ComputerName $hostB -Port 8765
$hostAHealth = Invoke-RestMethod -Uri 'http://127.0.0.1:8765/health' -TimeoutSec 5
$hostBHealth = Invoke-RestMethod -Uri "$remoteWorker/health" -TimeoutSec 5
$hostAHealth, $hostBHealth | Select-Object ready,host_alias,worker_alias,python_version,schema_version,wire_version,build_digest
if (-not $hostAHealth.ready -or -not $hostBHealth.ready -or $hostAHealth.build_digest -ne $hostBHealth.build_digest) {
    throw 'Worker readiness or build compatibility check failed.'
}
$hostAHealth.versions | ConvertTo-Json
$hostBHealth.versions | ConvertTo-Json
```

Confirm distinct physical machines and the expected aliases and Python versions. Run the functional check once against a fresh output directory. It compares both the fixed grid and first-usable-day arm with sequential replay, verifies the oracle counts and requires validated work from both host aliases.

```powershell
$acceptanceRoot = Join-Path $PWD ('database\data\vht-t6-two-host-' + [guid]::NewGuid().ToString('N'))
.\.venv\Scripts\python.exe -B experiments/vht_replay/check_distributed.py --output $acceptanceRoot --mode two_host_http --worker 'http://127.0.0.1:8765' --worker $remoteWorker
```

For the same-host control, replace the mode with `same_host_http_control` and the second URL with `http://127.0.0.1:8766`. For the process pool check, use `--mode local_processes` and omit both worker arguments. Use a fresh output directory each time. The expected first-usable-day totals are 585 roster patients, 458 issued forecasts, 258 usable targets and 205 agreements.

For the app check, set `$env:VHT_REPLAY_TWO_HOST_WORKERS = "http://127.0.0.1:8765,$remoteWorker"` in the Streamlit shell before launching it with the shared analysis root. Open **Cohort research**, choose **Two-host HTTP workers** under **Execution mode**, and check readiness. Submit the default cohort once, refresh status and inspect the completed generation. While it is pending, switch to **Patient workspace**, then return and confirm the same request is tracked. Under **Generation provenance and execution statistics**, verify the mode, both aliases, processed counts and matching digests. Restart the coordinator and Streamlit with a fresh shared root for each repeated preflight, including when switching to another execution configuration.

For a failure check, stop Host B's worker using Ctrl+C and submit a fresh specification. One compatible desktop worker can complete the replay and its alias should be the only one under completed execution statistics. Stop both workers, submit another fresh specification and wait for **Incomplete**. Check that the corresponding generation is absent from the completed selector. Restart the workers, use **Retry incomplete generation**, and verify the same generation ID completes once. Check that a retrospective first-usable-day generation is absent from both restricted selectors, and that opening its real example from retrospective review starts restricted patient replay at day 31.

When finished, stop the worker terminals, coordinator and Streamlit with Ctrl+C. If the temporary firewall rule was added, remove it in elevated PowerShell on Host B using `Remove-NetFirewallRule -Name 'VHT-T6-Worker-8765'`. Close the shells to discard the temporary environment variables and retain the acceptance records. T6 demonstrated functional execution across two physical Windows hosts. These steps can re-establish readiness on compatible hosts.

## Replay and execution records

The job record pins the source manifest, canonical specification and execution configuration. The coordinator resumes pending requests after restart by recomputing uncommitted batches with the same job keys. The completed generation manifest is the publication marker. An incomplete job is explicitly retryable with the original configuration. Copy and hash the incomplete `cohort_jobs/<generation-id>.json` before retry changes it. The short analysis writer lock is shared with interactive issuance. If the storage process dies during that short lock and leaves `.writer.lock`, inspect its recorded host, PID and start time. Verify on the owning host that the process is gone before removing that specific lock. The separate cohort coordinator lock is released by the operating system when its process exits.

HTTP uses explicit private IPv4 endpoints, peer IP allowlisting and plain JSON. Keep it on the trusted project LAN. Defaults are 32 patients per batch, two in-flight jobs, three total attempts per logical batch and a 10-second socket timeout. The wire bounds are 64 patients, up to 64 cutoff-policy scopes, 8 MiB per request body and 16 MiB per response body. The coordinator splits an oversized serialized batch when possible. A single patient input above the request limit or a response above the limit is reported as an incomplete attempt. After loss the coordinator can use another compatible worker, so compare reported host aliases with the intended topology.

Execution records use monotonic wall-clock durations in seconds. These fields are separate from canonical results.

| Metric | Measurement |
| --- | --- |
| `coordinator_seconds` | From claim through the measured persistence work, before writing the final manifest. Includes source reload, worker readiness, transport, validation, coordination and progress writes. Excludes queue time and the final manifest write. On failure it ends before persisting the incomplete status. |
| `worker_seconds` | Sum of reported elapsed kernel calls with validated replies, including a reported repeated reply. Calls can overlap across workers. Excludes request decoding, response encoding, network and unknown compute on lost replies. IDs and counts are available per batch. |
| `reduction_seconds` | Time to validate and reduce the complete roster, including reused results. |
| `persistence_seconds` | Result hashing, writer-lock acquisition, staged-source verification and atomic result commits up to creation of the immutable manifest. |
| `progress_persistence_seconds` | Time to acquire the writer lock and atomically update persisted progress during coordination. Included in coordinator elapsed. |
| `request_bytes`, `response_bytes` | HTTP replay JSON body bytes submitted successfully by the client and body bytes received, summed across batch attempts where known. Excludes headers, readiness traffic, wire overhead and bytes that cannot be observed after a failed socket operation. Native paths report zero. |
| Workload and attempts | Per-batch patient and observed input counts, result rows, digests and attempts. Generation fields include processed, reused and removed patients, successful worker aliases, batch and concurrency limits, retries, failed requests/batches, and duplicate replies. |
| Identities | Manifest, specification, batch input/output and canonical generation result digests. Build, wire, model, projector, mapping and comparison versions are recorded along with runtime versions. |

Use `Coordinator.submit`, `run_next` and `get_generation` with a separate analysis root per measured run to exercise a configuration without coalescing complete generations. The acceptance command checks functional equivalence. [benchmark.json](benchmark.json) describes the original planned workload, repetitions and failure cases. The formal E4 harness revision `d77d65d`, executed configuration and associated evidence await handover.
