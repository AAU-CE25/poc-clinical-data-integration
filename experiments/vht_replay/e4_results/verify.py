"""Verify the E4 handoff in place with Python 3.11+ (no network, Git or study data)."""
import argparse
from collections import Counter
import csv
from hashlib import sha256
import itertools
import json
from pathlib import Path, PurePosixPath
import shutil
import subprocess
import sys
import tempfile
from zipfile import ZipFile

sys.dont_write_bytecode = True
HERE = Path(__file__).resolve().parent
PROJECT = HERE.parent / "implementation" if HERE.name == "evidence" else HERE.parents[2]
SCRIPTS = PROJECT / "experiments/vht_replay"
WINDOWS = HERE / "windows"
LINUX = HERE / "linux"
SOURCE = "d77d65d5aa8e8b7a6b234f55d05b4e8fe879d825"
FROZEN = "c2ecc315da8c6392692bf156704587ae478b1f12"
ARCHIVE = "0946451ae8603dbf51796266821bd77eac0b689fadcd2047bc54c5f3058e7520"


def check(ok, name):
    if not ok:
        raise ValueError("E4 mismatch: " + name)


def read(path):
    return json.loads(path.read_bytes())


def sha(path):
    return sha256(path.read_bytes()).hexdigest()


def verify_files():
    for line in (HERE / "SHA256SUMS").read_text(encoding="utf-8").splitlines():
        expected, path = line.split("  ", 1)
        check(sha(HERE / path) == expected, path)
    src = read(WINDOWS / "plan.json")["source"]
    check(src["checkout"] == SOURCE and src["frozen_revision"] == FROZEN, "revisions")
    for filename, digest in src["script_sha256"].items():
        if filename != "oracle.json" or HERE.name != "evidence":
            check(sha(SCRIPTS / filename) == digest, filename + " (use LF checkout)")
    check(sha(SCRIPTS / "e4_report.py") == read(HERE / "revisions.json")["report_script_sha256"], "report code")
    check(sha(PROJECT / "database/src/lakehouse_poc/vht_replay/coordinator.py") ==
          src["coordinator_sha256"], "coordinator")
    worker = read(HERE / "worker/worker-manifest.json")
    package = HERE / "worker/vht-worker.zip"
    check(worker == read(WINDOWS / "plan.json")["worker_bundle"] and
          sha(package) == worker["archive_sha256"], "worker archive")
    with ZipFile(package) as z:
        check(len(z.namelist()) == len(worker["module_sha256"]) == 9, "worker set")
        for name, hexdigest in worker["module_sha256"].items():
            check(sha256(z.read(name)).hexdigest() == hexdigest ==
                  sha(PROJECT / "database/src" / name), name)
    return src


def unpack(dst):
    archive = WINDOWS / "official-fbd88028.zip"
    check(sha(archive) == ARCHIVE, "original Windows ZIP")
    with ZipFile(archive) as z:
        for info in z.infolist():
            parts = PurePosixPath(info.filename.replace("\\", "/")).parts
            check(parts and parts[0] == "share" and ".." not in parts and
                  all(":" not in part for part in parts) and parts[-1].endswith(".json"), "member path")
            out = dst.joinpath(*parts)
            out.parent.mkdir(parents=True, exist_ok=True)
            with out.open("xb") as f:
                f.write(z.read(info))
    share = dst / "share"
    for name in ("plan.json", "complete.json"):
        check(sha(share / name) == sha(WINDOWS / name), name)
    return share


def grid(share, tmp):
    sys.path.insert(0, str(SCRIPTS))
    import e4_report
    rows, plan = e4_report.load_run(share)
    cells, pairs = e4_report.summarize(rows)
    cfg = read(SCRIPTS / "benchmark.json")
    check(plan["pinned_config"] == cfg and plan["profile"] == "grid" and not plan["omitted"], "grid")
    keys = [(r["multiplier"], r["percent"], r["executor"], r["replay"], r["repetition"]) for r in rows]
    check(len(rows) == len(set(keys)) == 240 and len(cells) == 48 and len(pairs) == 360 and
          set(keys) == set(itertools.product([1, 10], [1, 10, 100], cfg["executors"],
                                              ["full", "selective"], range(1, 6))), "factorial design")
    check(len(read(share / "complete.json")["files"]) == 266, "evidence inventory")
    for key, records in (("cells", cells), ("trials", rows), ("paired", pairs)):
        name = key + ".csv"
        e4_report.csv_out(tmp / name, records)
        with (tmp / name).open(encoding="utf8", newline="") as a, \
             (HERE / "results/analysis" / name).open(encoding="utf8", newline="") as b:
            check(list(csv.DictReader(a)) == list(csv.DictReader(b)), name)
    observed = subprocess.check_output([sys.executable, "-B", str(HERE / "results/contrasts.py")])
    check(json.loads(observed) == read(HERE / "results/contrasts.json"), "paired contrasts")
    check(sum(r["two_hosts_contributed"] for r in rows) == 55, "two-host participation")
    for f in (share / "preflight").glob("*.json"):
        a = read(f)["acceptance"]
        for i in [0, 2]:
            check(all(a[i][k] == a[i+1][k] for k in ("arm", "input_digest", "output_digest", "generation_id")),
                  f.stem + " preflight")
    for f in (share / "warmups").glob("*.json"):
        t = read(f)
        check(t["valid"] and t["actual"] == t["reference"] and all(t["checks"].values()), f.stem)
    return rows, plan


def linux(share, rows, plan):
    record = read(LINUX / "reference_check.json")
    check(record["recorded_checkout"] == SOURCE and record["archive_sha256"] == plan["source"]["archive_sha256"]
          and record["build_digest"] == plan["source"]["compatibility"]["build_digest"] and
          record["plan_sha256"] == sha(share / "plan.json"), "Linux provenance")
    seen = set()
    for item in record["references"]:
        tag = item["workload"]
        size, suffix = tag.split("-")
        factor = int(size[1:])
        pct = 0 if suffix == "base" else int(suffix[1:])
        ref = read(share / "references" / (tag + ".json"))
        targets = [r for r in rows if r["multiplier"] == factor and r["percent"] == pct]
        fields = ("manifest_digest", "generation_id", "results_digest")
        coverage = json.dumps(ref["coverage"], sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        check(sha256(coverage.encode()).hexdigest() == item["coverage_sha256"] and item["reference_match"]
              and item["patients"] == 585 * factor and item["rows"] == 4 * item["patients"]
              and len(targets) == item["matching_trial_signatures"] == (40 if pct else 0)
              and all(item[k] == ref[k] and all(t[k] == ref[k] for t in targets) for k in fields), tag)
        seen.add((factor, pct))
    check(len(record["references"]) == 8 and seen == set(itertools.product([1, 10], [0, 1, 10, 100]))
          and record["linked_trial_signatures"] == 240, "Linux coverage")


def recovery(folder, src):
    protocol = read(folder / "protocol.json")
    reference = protocol["reference"]
    check(protocol["build"] == src["compatibility"] and protocol["coordinator_sha256"] == src["coordinator_sha256"]
          and sha(SCRIPTS / "e4_faults.py") == protocol["script_sha256"], "fault code")
    retry = {"partial_exhaustion": 32, "no_compatible_worker": 0}
    cases = {"worker_loss", "response_loss", "duplicate_response"} | set(retry)
    summary = read(folder / "summary.json")
    check(Counter(a["case"] for a in summary) == Counter(list(cases) + list(retry)), "seven attempts")
    for case in sorted(cases):
        report = read(folder / (case + ".json"))
        attempts = report["attempts"]
        check(report["canonical_match"] and report["verified_rows"] == 132 and
              report["output_digest"] == reference["results_digest"], case)
        recorded = [a for a in summary if a["case"] == case]
        check(len(attempts) == len(recorded), case + " attempt count")
        for a, s in zip(attempts, recorded):
            check(all(a[k] == s[k] for k in ("attempt", "action", "generation_id", "status",
                  "complete_selector_count", "validated_patients")) and a["generation_id"] == reference["generation_id"],
                  case + " summary")
        if case in retry:
            first = attempts[0]
            check(first == read(folder / (case + "-attempt-01.json"))["attempt"] and
                  first["status"] == "incomplete" and first["complete_selector_count"] == 0 and
                  first["validated_patients"] == retry[case] and attempts[1]["action"] == "retry", case + " initial failure")
        last = attempts[-1]
        run = last["execution"]
        check(last["complete_selector_count"] == 1 and last["status"] == "complete" and
              last["validated_patients"] == 33 and run["output_digest"] == reference["results_digest"] and
              run["retries"] == int(case in ("worker_loss", "response_loss")) and
              run["duplicate_replies"] == int(case == "duplicate_response"), case + " final publication")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--extract", type=Path, help="Copy verified JSON files into a NEW share directory")
    args = parser.parse_args()
    src = verify_files()
    print("PASS  File checksums, pinned code, worker modules and deployment archive")
    with tempfile.TemporaryDirectory(prefix="e4-") as work:
        tmp = Path(work)
        share = unpack(tmp)
        rows, plan = grid(share, tmp)
        print("PASS  Windows: 240/240 matched, 48 cells, 360 paired comparisons, CSVs reproduced")
        linux(share, rows, plan)
        print("PASS  Linux records: 2 bases, 6 targets and 240 linked signatures")
        recovery(HERE / "recovery", src)
        print("PASS  Recovery: 5 cases, 7 attempts, 2 incomplete attempts withheld, 5 correct publications")
        if args.extract:
            shutil.copytree(share, args.extract)
            print("Extracted:", args.extract)
    print("Audit of stored evidence only; no patient-level replay or timed trial was run.")


if __name__ == "__main__":
    main()
