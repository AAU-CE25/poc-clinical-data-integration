# Two physical hosts for E4

Use this route only when a second, authorized physical computer is available on a trusted private network. The worker receives study histories as plain HTTP JSON. If the hosts or network are unavailable, omit all remote flags and label the HTTP runs as a **same-host control**. A second process or loopback address does not constitute a second machine.

## Quick route: two Windows PCs (PowerShell 5.1+)

Use the same Python 3.11+ release on each PC if possible. No Python packages, Streamlit or imaging assets are required. On A use a full Git checkout with the E4 scripts and frozen commit history. On B only Python and the transferred files are needed. Check `python --version`; if the default is missing or too old, use `py --list` and select a suitable interpreter. If necessary, install Python from [python.org](https://www.python.org/downloads/windows/). For example, on **each** machine with 3.13 installed:

```powershell
$pythonExe = py -3.13 -c "import sys; print(sys.executable)"
```

If `python` already points to the right release, use `$pythonExe = 'python'` instead. Use `Get-NetIPAddress -AddressFamily IPv4` on each PC to identify the actual LAN adapter, and `Get-NetConnectionProfile` on B to check that it is on a trusted Private network. Avoid VPN, public and virtual interfaces.

1. **On A**, from the repository root, create a fresh transfer directory. Record the three printed hashes (worker ZIP, Python verifier, PowerShell helper) independently of the files. Transfer **all four files** in the printed directory to a new directory on B.

```powershell
$e4 = '.\experiments\vht_replay\e4_windows.ps1'
& $e4 bundle -Python $pythonExe
```

2. **On B**, open PowerShell in that copied directory. Check the PowerShell helper hash against A before running it. Supply the two other hashes and the private addresses at the prompts. Once verification succeeds, send **only** `host-b.json` back into A's original transfer directory. Keep B's worker running in that terminal.

```powershell
$psSHA = Read-Host 'PowerShell helper SHA-256 printed on A'
if ((Get-FileHash .\e4_windows.ps1 -Algorithm SHA256).Hash -ne $psSHA.Trim()) { throw 'Wrong helper' }
.\e4_windows.ps1 worker -Python $pythonExe
```

3. **On A**, in the original shell, specify the original transfer folder. Use a short smoke test first. It executes eight trials on the 585-patient workload at 1% changed, plus a separate multi-batch preflight. It is not a five-repeat performance result. Run the full grid in a separate fresh directory once the smoke test succeeds. Record actual link and competing activity at both prompts.

```powershell
$transfer = Read-Host 'Paste the original transfer folder on A, without quotes'
& $e4 benchmark -Python $pythonExe -Transfer $transfer -Profile smoke
```

After **Completed** appears, launch the comparison:

```powershell
& $e4 benchmark -Python $pythonExe -Transfer $transfer -Profile grid
```

The grid includes 240 measured trials, plus setup and warm-ups. The helper also runs the [report generator](e4.md#evidence-and-comparisons) into a separate analysis/ directory. A full grid should yield 48 cells, 360 paired comparisons and a placement.tex table for review. Default output is a fresh, short path under `$env:LOCALAPPDATA\E4`; use `-OutputBase` for another private, short local path. Keep the process logs and review `share/complete.json` and the per-trial checks. Share **only** `share/` after inspection. The `private/` directory contains patient-level artifacts and local configuration. Stop B with Ctrl+C after the run. The helper does not change policy, install packages or modify firewall rules. If local script policy restricts PowerShell files, the direct Python route below performs the same operation. Use either route; do not reuse a previous transfer or output directory for a new campaign.

## Direct Python alternative

### 1. Host A: prepare the worker

Run from the repository root with Git history and Python 3.11 or newer. Use the same Python release on both machines where possible. The example uses the Windows Python launcher; change both version selectors together if needed.

```powershell
$transfer = Join-Path $PWD ('data\e4-transfer-' + [guid]::NewGuid().ToString('N'))
py -3.13 -B experiments/vht_replay/e4_hosts.py bundle --output $transfer
if ($LASTEXITCODE -ne 0) { throw 'Worker packaging failed' }
Write-Output $transfer
```

Record the two printed SHA-256 values separately. Copy the three files in the new directory to Host B by the approved transfer method: `vht-worker.zip`, `worker-manifest.json` and `e4_hosts.py`. The ZIP has only the nine modules specified by the [deployment recipe](distributed.md#prepare-the-laptop); it contains no patient records. The packager checks the frozen source, retrieves the original Git blobs independent of checkout line endings, fixes ZIP entry order and metadata, and records the module hashes, build and protocol. Use a fresh directory for every attempt.

### 2. Host B: verify and start one worker

Open PowerShell in the directory containing the three transferred files. Compare the verifier hash against the value shown independently on Host A **before** running the verifier.

```powershell
$helperSHA = Read-Host 'Verifier SHA-256 printed on Host A'
if ((Get-FileHash .\e4_hosts.py -Algorithm SHA256).Hash -ne $helperSHA.Trim()) { throw 'Wrong verifier' }
$zipSHA = Read-Host 'Worker ZIP SHA-256 printed on Host A'
py -3.13 -I -B .\e4_hosts.py verify --source . --destination .\worker --inventory .\host-b.json --expected-sha256 $zipSHA.Trim()
if ($LASTEXITCODE -ne 0) { throw 'Transfer verification failed' }
$hostA = Read-Host 'Coordinator private IPv4 address'
$hostB = Read-Host 'Worker private IPv4 address'
Set-Location .\worker
$env:PYTHONPATH = $PWD.Path
py -3.13 -B -m lakehouse_poc.vht_replay.worker --bind $hostB --port 8765 --host-alias host-b --worker-alias remote-1 --allow-coordinator $hostA --timeout 10
```

Copy `host-b.json` back to the original transfer directory on Host A, using another window if necessary. Leave the worker running. The receipt is written only after verifying the ZIP hash, exact member set, each extracted file and the independently imported worker build. The verifier refuses to reuse an existing extraction directory or overwrite an inventory. If the private LAN blocks access, follow the limited private-profile procedure in [distributed.md](distributed.md#prepare-the-laptop); do not disable the firewall.

### 3. Host A: verify and measure

Confirm with the operator that Host B is a different physical machine. Aliases, IP addresses and the inventory cannot prove this. Note the link type, other activity, power mode and any hardware or Python differences. Keep both machines awake and on stable power. In the **same Host A shell** used in step 1:

```powershell
$hostB = Read-Host 'Worker private IPv4 address'
$remoteWorker = "http://${hostB}:8765"
$health = Invoke-RestMethod -Uri "$remoteWorker/health" -TimeoutSec 5
if (-not $health.ready -or $health.host_alias -ne 'host-b') { throw 'Unexpected worker readiness' }
$out = Join-Path $env:LOCALAPPDATA ('E4\run-' + [guid]::NewGuid().ToString('N').Substring(0, 10))
py -3.13 -B experiments/vht_replay/run_e4.py --profile grid --output $out --remote-worker $remoteWorker --remote-inventory (Join-Path $transfer 'host-b.json') --link wired --confirm-two-hosts --load-note 'Record the actual competing work on both PCs here'
if ($LASTEXITCODE -ne 0) { throw 'Inspect the preserved run before starting a new one' }
```

Replace the example load note and set the actual link type (`wired`, `wireless` or `mixed`). The harness starts the local loopback workers itself. Do not start a separate coordinator or web application in its analysis directory. Review the multi-batch preflight and **actual** worker participation, not just readiness. For a 585-patient roster with 1% changed, selective replay processes six histories in a single batch: only one worker can contribute. Retain the timing as a one-batch result under the configured topology; it cannot demonstrate two-host parallelism.

Stop the worker with Ctrl+C and remove any temporary access rule when finished. Keep the original private run directories intact. Record unsuccessful attempts separately; before an intentional retry, preserve and hash the incomplete job and associated evidence as specified in the [E4 handover](../../docs/vht/handover-e4.md#preflight).

## Inventory interpretation

The receipt reports OS-visible CPU model, logical processors, physical cores where exposed, affinity, RAM, OS and Python details. Linux also records available POSIX limits and readable process cgroup v2 caps. Windows uses a narrow CIM query and inherited process affinity; if detail is unavailable, the value is null. A missing limit does **not** mean unlimited. Virtualized hardware counts do not guarantee exclusive physical resources. Record any unmanaged limits and competing activity separately. No hostnames, network addresses, user names or hardware serials are needed in shared results.
