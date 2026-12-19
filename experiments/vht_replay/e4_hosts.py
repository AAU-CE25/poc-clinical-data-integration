"""Alias-only host inventory and reproducible E4 worker transfer (Python 3.11+)."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile, ZipInfo


ROOT = Path(__file__).resolve().parents[2] if len(Path(__file__).resolve().parents) >= 3 else None
FROZEN = "c2ecc315da8c6392692bf156704587ae478b1f12"
MODULES = ("lakehouse_poc/__init__.py",) + tuple(
    "lakehouse_poc/vht_replay/" + name + ".py" for name in (
        "__init__", "identity", "observations", "state", "execution", "records", "cohort", "worker"
    )
)


def _read(path):
    try:
        return Path(path).read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def _win_info():
    # Select individual properties, never serialize a whole CIM/Process object.
    command = """
    $ErrorActionPreference = 'Stop'
    $cpu = @(Get-CimInstance Win32_Processor)
    $ram = (Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory
    $cores = ($cpu | Measure-Object NumberOfCores -Sum).Sum
    $affinity = [Convert]::ToString((Get-Process -Id $PID).ProcessorAffinity.ToInt64(),2)
    @{cpu_model=$cpu[0].Name.Trim(); physical_cores=[int]$cores; ram_bytes=[long]$ram;
      affinity_cpus=($affinity -replace '0','').Length} | ConvertTo-Json -Compress
    """
    try:
        return json.loads(subprocess.check_output(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command],
            timeout=15, stderr=subprocess.DEVNULL, text=True
        ))
    except (OSError, subprocess.SubprocessError, ValueError):
        return {}


def host_info():
    """Best-effort OS-visible resources; no hostname, serial, user or network identity."""
    data = {
        "os": platform.system(), "os_release": platform.release(),
        "architecture": platform.machine(), "python_version": platform.python_version(),
        "python_implementation": platform.python_implementation(),
        "cpu_model": platform.processor() or None, "logical_cpus": os.cpu_count(),
        "physical_cores": None, "affinity_cpus": None, "ram_bytes": None, "limits": {},
    }
    if os.name == "nt":
        data.update(_win_info())
        return data
    if hasattr(os, "sched_getaffinity"):
        data["affinity_cpus"] = len(os.sched_getaffinity(0))
    try:
        data["ram_bytes"] = os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")
    except (AttributeError, OSError, ValueError):
        pass
    if sys.platform == "linux":
        cores = set()
        for paragraph in _read("/proc/cpuinfo").split("\n\n"):
            fields = dict(tuple(part.strip() for part in line.split(":", 1))
                          for line in paragraph.splitlines() if ":" in line)
            if "model name" in fields:
                data["cpu_model"] = fields["model name"]
            if "core id" in fields and "physical id" in fields:
                cores.add((fields["physical id"], fields["core id"]))
        data["physical_cores"] = len(cores) or None
        for line in _read("/proc/self/cgroup").splitlines():
            if line.startswith("0::"):
                directory = Path("/sys/fs/cgroup") / line[3:].lstrip("/")
                for name in ("cpu.max", "memory.max", "pids.max"):
                    raw = _read(directory / name)
                    if raw:
                        data["limits"]["cgroup_v2_" + name] = raw
    import resource
    for key in ("RLIMIT_CPU", "RLIMIT_AS", "RLIMIT_NPROC", "RLIMIT_NOFILE"):
        if hasattr(resource, key):
            values = resource.getrlimit(getattr(resource, key))
            data["limits"][key] = {
                name: "unlimited" if limit == resource.RLIM_INFINITY else limit
                for name, limit in zip(("soft", "hard"), values)
            }
    return data


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _write_json(path, data):
    with path.open("x", encoding="utf-8") as file:
        json.dump(data, file, indent=2, sort_keys=True, allow_nan=False)
        file.write("\n")


def _frozen_modules():
    """Reject changed sources; package Git bytes, independent of checkout line endings."""
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=ROOT)

    guarded = "database/src/lakehouse_poc"
    git("merge-base", "--is-ancestor", FROZEN, "HEAD")
    git("diff", "--exit-code", "--quiet", FROZEN, "--", guarded)
    if git("status", "--porcelain", "--untracked-files=all", "--", guarded):
        raise ValueError("Restore the frozen worker source before packaging.")
    modules = {}
    for name in MODULES:
        path = "database/src/" + name
        data = git("show", FROZEN + ":" + path)
        if data.replace(b"\r\n", b"\n") != (ROOT / path).read_bytes().replace(b"\r\n", b"\n"):
            raise ValueError(f"Local module differs from frozen source: {name}")
        modules[name] = data
    return modules


def _compatibility(directory):
    # Isolated import: neither an editable package nor PYTHONPATH may mask the staged build.
    script = ("import json,sys; sys.path.insert(0,sys.argv[1]); "
              "from lakehouse_poc.vht_replay.worker import compatibility; "
              "print(json.dumps(compatibility()))")
    return json.loads(subprocess.check_output(
        [sys.executable, "-I", "-B", "-c", script, str(directory.resolve())], text=True
    ))


def _stage(directory, modules):
    for name, data in modules.items():
        path = directory / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return {name: _sha((directory / name).read_bytes()) for name in MODULES}


def bundle(outdir):
    """Package the nine pinned modules without path, clock or compression differences."""
    modules = _frozen_modules()
    outdir = Path(outdir)
    outdir.mkdir(parents=True, exist_ok=False)
    archive = outdir / "vht-worker.zip"
    with ZipFile(archive, "x") as zip_file:
        for name in sorted(modules):
            entry = ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            zip_file.writestr(entry, modules[name])
    with TemporaryDirectory() as tmp:
        stage = Path(tmp)
        hashes = _stage(stage, modules)
        manifest = {**_compatibility(stage), "frozen_revision": FROZEN,
                    "archive_sha256": _sha(archive.read_bytes()), "module_sha256": hashes}
    _write_json(outdir / "worker-manifest.json", manifest)
    (outdir / "e4_hosts.py").write_bytes(Path(__file__).read_bytes())
    return manifest


def verify_transfer(source, destination, expected_sha256):
    """Check the separately supplied sender hash before importing any worker code."""
    source, destination = Path(source), Path(destination)
    archive = source / "vht-worker.zip"
    manifest = json.loads((source / "worker-manifest.json").read_text(encoding="utf-8"))
    if (_sha(archive.read_bytes()) != expected_sha256.lower()
            or manifest["archive_sha256"] != expected_sha256.lower()
            or manifest["frozen_revision"] != FROZEN):
        raise ValueError("Worker archive hash or frozen revision mismatch.")
    with ZipFile(archive) as zip_file:
        if sorted(zip_file.namelist()) != sorted(MODULES):
            raise ValueError("Expected exactly the nine worker modules.")
        modules = {name: zip_file.read(name) for name in MODULES}
    destination.mkdir(parents=True, exist_ok=False)
    hashes = _stage(destination, modules)
    if hashes != manifest["module_sha256"]:
        raise ValueError("Extracted worker module hashes differ from the sender manifest.")
    compatibility = _compatibility(destination)
    if any(manifest.get(key) != value for key, value in compatibility.items()):
        raise ValueError("Extracted worker has incompatible build or protocol.")
    return {"host_alias": "host-b", "verified": True, "host": host_info(), "bundle": manifest}


def verify_inventory(manifest, inventory):
    """Check receipt content; physical separation still needs operator confirmation."""
    if (inventory.get("host_alias") != "host-b" or inventory.get("verified") is not True
            or inventory.get("bundle") != manifest
            or not isinstance(inventory.get("host"), dict)
            or not inventory["host"].get("python_version")):
        raise ValueError("Host B inventory lacks verified matching worker-transfer evidence.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    sender = commands.add_parser("bundle")
    sender.add_argument("--output", type=Path, required=True)
    receiver = commands.add_parser("verify")
    receiver.add_argument("--source", type=Path, required=True)
    receiver.add_argument("--destination", type=Path, required=True)
    receiver.add_argument("--inventory", type=Path, required=True)
    receiver.add_argument("--expected-sha256", required=True)
    args = parser.parse_args()
    if args.action == "bundle":
        manifest = bundle(args.output)
        print("Worker ZIP SHA-256:", manifest["archive_sha256"])
        print("Verifier SHA-256:", _sha((args.output / "e4_hosts.py").read_bytes()))
    else:
        inventory = verify_transfer(args.source, args.destination, args.expected_sha256)
        _write_json(args.inventory, inventory)
        print("Verified archive, nine extracted modules, build and protocol. Inventory saved.")


if __name__ == "__main__":
    main()
