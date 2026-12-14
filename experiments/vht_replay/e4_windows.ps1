# E4 helper for Windows PowerShell 5.1+; no elevation, installs or firewall changes.
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true, Position = 0)]
    [ValidateSet('bundle', 'worker', 'benchmark')] [string] $Role,
    [string] $Python = 'python',
    [string] $Transfer,
    [ValidateSet('smoke', 'native', 'scaled', 'scale-check', 'minimum', 'grid')]
    [Alias('Profile')] [string] $RunProfile = 'smoke',
    [string] $OutputBase = (Join-Path $env:LOCALAPPDATA 'E4')
)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

function Invoke-Python([string[]] $Arguments) {
    & $Python @Arguments
    if ($LASTEXITCODE -ne 0) { throw "Python failed (exit $LASTEXITCODE). Keep the original run for inspection." }
}
function Require-File([string] $Path) {
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) { throw "Missing file: $Path" }
}
function Read-Lan([string] $Label, [bool] $Local) {
    $address = (Read-Host "$Label private IPv4 address").Trim()
    if ($address -notmatch '^(10\.|192\.168\.|172\.(1[6-9]|2[0-9]|3[01])\.)' -or
        $address -notmatch '^([0-9]{1,3}\.){3}[0-9]{1,3}$' -or
        ([ipaddress]$address).ToString() -ne $address) { throw 'Use an RFC 1918 IPv4 address.' }
    $matchesHere = @(Get-NetIPAddress -AddressFamily IPv4 | Where-Object { $_.IPAddress -eq $address })
    if ($Local) {
        if ($matchesHere.Count -ne 1) { throw 'The worker must bind to a single local IPv4 interface.' }
        $lan = Get-NetConnectionProfile -InterfaceIndex $matchesHere[0].InterfaceIndex
        if ($lan.NetworkCategory -ne 'Private') { throw 'Use a trusted private network for the worker.' }
    } elseif ($matchesHere.Count -gt 0) {
        throw 'The peer address belongs to this machine. Use a second physical computer.'
    }
    return $address
}
function Read-Choice([string] $Prompt, [string[]] $Options) {
    $value = (Read-Host "$Prompt ($($Options -join '/'))").Trim().ToLowerInvariant()
    if ($value -notin $Options) { throw 'Enter one of the listed options.' }
    return $value
}

if (-not (Get-Command -Name $Python -CommandType Application -ErrorAction SilentlyContinue)) {
    throw 'Select Python 3.11+ with -Python C:\path\to\python.exe. Use py --list to find installed releases.'
}
$Python = (Get-Command -Name $Python -CommandType Application | Select-Object -First 1).Source
Invoke-Python @('-I','-B','-c','import sys; print(sys.version); sys.exit(0 if sys.version_info >= (3,11) else 1)')
$tag = [guid]::NewGuid().ToString('N').Substring(0, 10)
$OutputBase = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($OutputBase)

if ($Role -eq 'worker') {
    if (-not $Transfer) { $Transfer = $PSScriptRoot }
    $Transfer = (Resolve-Path -LiteralPath $Transfer).Path
    foreach ($file in 'vht-worker.zip', 'worker-manifest.json', 'e4_hosts.py') {
        Require-File (Join-Path $Transfer $file)
    }
    $helper = Join-Path $Transfer 'e4_hosts.py'
    $expected = (Read-Host 'Verifier SHA-256 printed on A').Trim()
    if ((Get-FileHash -LiteralPath $helper -Algorithm SHA256).Hash -ne $expected) { throw 'Wrong verifier hash.' }
    $zipHash = (Read-Host 'Worker ZIP SHA-256 printed on A').Trim()
    $hostA = Read-Lan 'Host A (coordinator)' $false
    $hostB = Read-Lan 'Host B (this worker)' $true
    $dest = Join-Path $OutputBase "worker-$tag"
    $receipt = Join-Path $Transfer 'host-b.json'
    if (Test-Path -LiteralPath $receipt) { throw 'Preserve the previous receipt and use a fresh transfer folder.' }
    Invoke-Python @('-I','-B',$helper,'verify','--source',$Transfer,'--destination',$dest,
                    '--inventory',$receipt,'--expected-sha256',$zipHash)
    Write-Host "Send only this receipt back to A: $receipt"
    Write-Host 'Leave this shell open. Stop with Ctrl+C after the run.'
    Push-Location -LiteralPath $dest
    try {
        Invoke-Python @('-E','-s','-B','-m','lakehouse_poc.vht_replay.worker','--bind',$hostB,
                        '--port','8765','--host-alias','host-b','--worker-alias','remote-1',
                        '--allow-coordinator',$hostA,'--timeout','10')
    } finally { Pop-Location }
    return
}

if (-not (Get-Command git -CommandType Application -ErrorAction SilentlyContinue)) { throw 'Host A requires Git.' }
$repo = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..\..')).Path
$helper = Join-Path $PSScriptRoot 'e4_hosts.py'
$runner = Join-Path $PSScriptRoot 'run_e4.py'
Require-File $helper
Require-File $runner
Require-File (Join-Path $repo 'experiments\vht_replay\benchmark.json')
if ($Role -eq 'bundle') {
    $folder = Join-Path $OutputBase "transfer-$tag"
    Invoke-Python @('-B',$helper,'bundle','--output',$folder)
    Copy-Item -LiteralPath $PSCommandPath -Destination $folder
    Write-Host ('PowerShell helper SHA-256: ' + (Get-FileHash -LiteralPath $PSCommandPath -Algorithm SHA256).Hash)
    Write-Host "Transfer all four files in this folder to B: $folder"
    return
}

if (-not $Transfer) { $Transfer = Read-Host 'Original transfer folder on A, containing the returned host-b.json' }
$receipt = Join-Path (Resolve-Path -LiteralPath $Transfer).Path 'host-b.json'
Require-File $receipt
$hostB = Read-Lan 'Host B (remote worker)' $false
$link = Read-Choice 'Actual LAN link' @('wired','wireless','mixed')
$loadA = Read-Choice 'Other activity on A' @('idle','light','busy','unknown')
$loadB = Read-Choice 'Other activity on B' @('idle','light','busy','unknown')
$answer = Read-Choice 'Different physical computers on the same trusted private network?' @('yes','no')
if ($answer -ne 'yes') { throw 'Two-host runs require two physical computers on a trusted LAN.' }
$out = Join-Path $OutputBase "run-$tag"
Write-Host "Profile: $RunProfile. Evidence directory: $out"
Invoke-Python @('-B',$runner,'--profile',$RunProfile,'--output',$out,'--remote-worker',"http://${hostB}:8765",
                '--remote-inventory',$receipt,'--link',$link,'--confirm-two-hosts',
                '--load-note',"Competing work reported by operator: host-a $loadA, host-b $loadB.")
Require-File (Join-Path $out 'share\complete.json')
Invoke-Python @('-B',(Join-Path $PSScriptRoot 'e4_report.py'),'--run',$out,'--output',(Join-Path $out 'analysis'))
Write-Host "Verified CSV tables: $out\analysis"
Write-Host "Completed. Share only the share subfolder; private contains patient-level data."
