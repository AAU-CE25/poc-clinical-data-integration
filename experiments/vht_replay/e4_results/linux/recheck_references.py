"""Recreate E4 base/target reference generations from the pinned archive.

Python 3.11+ standard library plus the project's own replay sources. Run:
  python -B recheck_references.py REPO EXTRACTED_SHARE --output reference_check.json
Use a trusted checkout of the recorded E4 build, with LF line endings. Only
aggregate JSON is written. Private temporary replay stores are removed on exit.
This is a fresh execution of the same software, not an independent clinical
validation, replay of the individual timed trials or a performance comparison.
"""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import platform
import sys
from tempfile import TemporaryDirectory

sys.dont_write_bytecode = True


def read(path):
    return json.loads(path.read_bytes())


def check(ok, label):
    if not ok:
        raise ValueError(f"Mismatch in {label}")


def checksum(path):
    return sha256(path.read_bytes()).hexdigest()


def verify(repo, share):
    scripts = repo / "experiments/vht_replay"
    core = repo / "database/src/lakehouse_poc/vht_replay"
    plan = read(share / "plan.json")
    complete = read(share / "complete.json")
    check(checksum(share / "plan.json") == complete["plan_sha256"], "plan hash")
    check(plan["profile"] == "grid" and complete["trials"] == 240, "grid")
    src = plan["source"]
    for filename in ("e4_workloads.py", "run_e4.py", "e4_hosts.py", "benchmark.json",
                     "check_distributed.py", "oracle.json"):
        check(checksum(scripts / filename) == src["script_sha256"][filename], filename)
    check(checksum(core / "coordinator.py") == src["coordinator_sha256"], "coordinator")
    sys.path[:0] = [str(scripts), str(repo / "database/src")]
    import run_e4 as runner
    from e4_workloads import ARCHIVE, build_base, build_target
    from e4_report import load_run
    from lakehouse_poc.vht_replay.identity import digest

    check(checksum(ARCHIVE) == src["archive_sha256"], "LUAD archive")
    check(runner.compatibility() == src["compatibility"], "kernel build")
    check(runner.CONFIG == plan["pinned_config"], "benchmark configuration")
    check(digest(runner.SPEC.payload()) == plan["spec_digest"] == digest(plan["specification"]),
          "specification")
    trials, _ = load_run(share)
    check(len(trials) == 240, "trial count")
    records = []
    for size in (1, 10):
        base = build_base(size)
        for pct in (0, 1, 10, 100):
            tag = f"x{size}-" + (f"p{pct}" if pct else "base")
            expected = read(share / "references" / (tag + ".json"))
            if pct:
                inputs, meta = build_target(base, pct, runner.CONFIG["seed"])
                meta["affected_ids_digest"] = digest(meta.pop("affected_ids"))
                check(meta == read(share / "workloads" / (tag + ".json")), tag + " recipe")
                check(meta["base_manifest_digest"] == base_digest, tag + " parent")
                check(meta["target_manifest_digest"] == expected["manifest_digest"], tag + " target")
            else:
                inputs = base
                base_digest = expected["manifest_digest"]
            check(digest(inputs.manifest()) == expected["manifest_digest"], tag + " input")
            with TemporaryDirectory(prefix="e4-ref-") as temp:
                generation = runner.reference(Path(temp) / "store", inputs)
                actual = runner.signature(generation)
                coverage = generation["results"]["summary"]
                check(len(coverage) == 4 and all(s["patients"] == 585 * size for s in coverage),
                      tag + " scopes")
                check({**actual, "coverage": coverage} == expected, tag + " signatures or coverage")
                check(digest(generation["results"]) == actual["results_digest"], tag + " output hash")
                rows = sum(len(p["rows"]) for p in generation["results"]["patients"])
                check(rows == 4 * len(inputs.histories), tag + " patient-scope count")
                del generation
            matched = [r for r in trials if r["multiplier"] == size and r["percent"] == pct]
            check(len(matched) == (40 if pct else 0), tag + " trial linkage")
            check(all(r[k] == v for r in matched for k, v in actual.items()), tag + " linked digests")
            records.append(dict(workload=tag, patients=len(inputs.histories), rows=rows,
                                observations=sum(len(h.observations) for h in inputs.histories),
                                coverage_sha256=digest(coverage), matching_trial_signatures=len(matched),
                                **actual, reference_match=True))
            print(tag + ": matched", file=sys.stderr, flush=True)
            del inputs
    return dict(method="Fresh sequential full replay of both bases and all six targets using the same "
                       "kernel; compares input and result digests, generation IDs, complete coverage and "
                       "per-trial signatures. No original trial-level patient records or timings replayed.",
                plan_sha256=complete["plan_sha256"], recorded_checkout=src["checkout"],
                archive_sha256=src["archive_sha256"], build_digest=src["compatibility"]["build_digest"],
                recheck_os=platform.system(), recheck_python=platform.python_version(),
                matched_bases=2, matched_targets=6, linked_trial_signatures=len(trials), references=records)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("repo", type=Path)
    parser.add_argument("share", type=Path)
    parser.add_argument("--output", type=Path, help="New output file (default: standard output)")
    args = parser.parse_args()
    result = verify(args.repo.resolve(), args.share.resolve())
    data = json.dumps(result, indent=2, sort_keys=True, allow_nan=False)
    if args.output:
        with args.output.open("x", encoding="utf-8", newline="\n") as f:
            print(data, file=f)
    else:
        print(data)
