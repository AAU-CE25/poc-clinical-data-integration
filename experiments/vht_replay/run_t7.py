"""Reproduce the frozen LUAD and synthetic E1/E2 evaluation in a fresh local root."""

import argparse
import hashlib
import os
import platform
import subprocess
import sys
import traceback
from datetime import datetime, timezone
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from xml.etree import ElementTree


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "database/src"))

from lakehouse_poc.vht_replay.cohort import implementation_versions
from lakehouse_poc.vht_replay.identity import canonical_json, digest
from lakehouse_poc.vht_replay.observations import ARCHIVE_NAME, load_luad_archive
from t7_cases import canonical_records, read_json, real_case, reopen, synthetic_case, write_json
from t7_cohort import read_raw, run_e2, write_csv
from t7_report import plot_results, write_report


CONFIG_DIGEST = "c4c9575a4949caa8bbd67d857ce10fac10da648b2df9c826db8aa99d473b5795"
FROZEN_PATHS = (
    "Visuals", "database", "ML", "pytest.ini", "experiments/vht_replay/oracle.json",
    "experiments/vht_replay/benchmark.json", "experiments/vht_replay/check_reference.py",
)
CORE = "database/tests/vht_replay/test_"
APP = "Visuals/tests/test_"
TEST_PATHS = [f"{CORE}{name}.py" for name in ("projection", "execution", "cohort")] + [
    f"{APP}{name}.py" for name in ("patient_evolution", "replay_sections", "cohort_evolution")
]
TEST_CONDITIONS = (
    ("Duplicate submission and immutable issued records", "test_real_issued_record_and_comparison_survive_reopen",
     "Retry returns one original payload; later comparisons preserve its bytes."),
    ("Wrong patient and incompatible build", "test_execution_rejects_stale_request_policy_patient_and_build",
     "Wrong patient, policy, context and build are rejected without committing a run."),
    ("Unsupported cohort and policy boundary", "test_unsupported_cohort_and_recency_boundary",
     "Unsupported cohort takes precedence; age 180 passes and age 181 is stale."),
    ("Incompatible input and precedence", "test_eligibility_precedence_and_no_future_inputs",
     "Parameterized input cases abstain for the appropriate primary reason with future input excluded."),
    ("Failed write and retry", "test_lock_contention_and_failed_atomic_write_can_retry",
     "Lock contention or interrupted atomic write leaves no run and retry commits once."),
    ("Canonical cohort equivalence", "test_batch_partitioning_and_digest_validation",
     "Partitioned results and canonical digest match the unpartitioned generation."),
    ("Versioned target selection", "test_fixture_correction_changes_evaluation_without_changing_run",
     "Original and corrected targets create distinct saved evaluations for the same immutable output."),
    ("Strict later target and conflict skipping", "test_strict_later_target_conflict_and_full_extract",
     "Evaluation skips conflicting and missing later days and requires explicit full extract scope."),
    ("Application issue, fresh session and rewind", "test_real_patient_issue_reopen_compare_and_return",
     "Fresh Streamlit session retrieves the issued output, compares both target rows and rewinds unchanged."),
    ("Restricted clinical information scope", "test_rewind_hides_future_runs_pins_comparisons_and_chart_points",
     "Rewind hides future runs, pins, comparisons and chart data."),
    ("Restricted fixture information scope", "test_fixture_scope_hides_future_arrival_even_at_same_event_day",
     "Future simulated arrivals remain hidden at an unchanged event day."),
    ("Full-extract review guard", "test_full_extract_comparison_requires_review_at_any_cutoff",
     "Full-extract comparison is restricted to explicit retrospective review."),
    ("Synthetic app correction and conflict", "test_synthetic_arrival_correction_review_and_tabular_presentation",
     "App compares both target revisions and blocks issuance at the conflicting day."),
)
CANONICAL_FILES = (
    "e1-correctness.json", "e1-canonical-records.json", "raw-reference.json", "raw-reconciliation.json",
    "observation-provenance.csv", "per-patient.jsonl", "e2-summary.csv", "primary-summary.csv",
    "first-usable-day.csv", "first-usable-day-label-transitions.csv", "supplementary-summary.csv",
    "paired-patients.csv", "paired-policy-transitions.csv", "paired-blocker-transitions.csv", "temporal-bins.csv",
    "exploratory-target-availability.csv", "report.md",
)


def now():
    return datetime.now(timezone.utc).isoformat()


def sha(path):
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def git(*args, root=ROOT):
    return subprocess.check_output(["git", *args], cwd=root, text=True, encoding="utf-8").strip()


def frozen_identity(frozen_revision, *, root=ROOT):
    try:
        frozen = git("rev-parse", "--verify", "--quiet", f"{frozen_revision}^{{commit}}", root=root)
    except subprocess.CalledProcessError as exc:
        raise ValueError(f"Frozen implementation commit {frozen_revision} is unavailable. Obtain its Git history.") from exc
    head = git("rev-parse", "HEAD", root=root)
    ancestry = subprocess.run(["git", "merge-base", "--is-ancestor", frozen, head], cwd=root, check=False)
    if ancestry.returncode:
        raise ValueError(f"Checkout {head} must be the frozen commit {frozen} or its descendant with verifiable history.")
    changed = git("diff", "--name-only", "--no-renames", frozen, head, "--", *FROZEN_PATHS, root=root)
    if changed:
        raise ValueError(f"Checkout changed frozen paths since {frozen}:\n{changed}")
    index_entries = git("ls-files", "-v", "--", *FROZEN_PATHS, root=root).splitlines()
    hidden = [entry for entry in index_entries if entry[0] == "S" or entry[0].islower()]
    if hidden:
        raise ValueError(f"Frozen paths have index flags that hide working-tree changes:\n" + "\n".join(hidden))
    dirty = git("status", "--porcelain=v1", "--untracked-files=all", "--", *FROZEN_PATHS, root=root)
    if dirty:
        raise ValueError(f"Frozen paths have staged, unstaged or untracked changes:\n{dirty}")
    return {
        "revision": frozen, "tree": git("rev-parse", f"{frozen}^{{tree}}", root=root),
        "replay_source_tree": git("rev-parse", f"{frozen}:database/src/lakehouse_poc/vht_replay", root=root),
        "visuals_tree": git("rev-parse", f"{frozen}:Visuals", root=root),
        "implementation_versions": dict(implementation_versions()),
        "executing_checkout": {"revision": head, "tree": git("rev-parse", f"{head}^{{tree}}", root=root),
                               "branch": git("branch", "--show-current", root=root)},
    }


def run_command(manifest, args, log):
    command = [sys.executable, "-B", *map(str, args)]
    started = now()
    result = subprocess.run(command, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            encoding="utf-8", errors="replace", env={**os.environ, "PYTHONUTF8": "1"}, check=False)
    if log is not None:
        log.write_text(result.stdout, encoding="utf-8")
    manifest["commands"].append({
        "argv": command, "started_utc": started, "finished_utc": now(),
        "exit_code": result.returncode, "log": log.name if log is not None else None,
    })
    return result


def run_e1(output, dataset, oracle, reference_rows, check, manifest):
    records, index = {}, {}
    for arm, execute_case in {
        "real": lambda: real_case(output, dataset, oracle["real"], reference_rows, check),
        "synthetic": lambda: synthetic_case(output, oracle["synthetic"], check),
    }.items():
        try:
            patient, run, comparisons = execute_case()
        except Exception:
            check(f"E1 {arm} execution", "Completed", traceback.format_exc(), "e1-correctness.json")
            continue
        index[arm] = {"patient_key": {"cohort_id": patient.cohort_id, "patient_id": patient.patient_id},
                      "run_id": run["run_id"]}
        records[arm] = {"run": run, "evaluations": sorted(comparisons, key=lambda row: row["evaluation_id"])}
    write_json(output / "e1-index.json", index)
    write_json(output / "e1-canonical-records.json", canonical_records(records))
    result = run_command(manifest, [HERE.relative_to(ROOT) / "run_t7.py", "--reopen", output.relative_to(ROOT)],
                         output / "e1-reopen.log")
    check("Fresh-process record reader exit", 0, result.returncode, "e1-reopen.log", "New Python process")
    if result.returncode == 0:
        reopened = read_json(output / "e1-reopened.json")
        for arm, original in records.items():
            check(f"E1 {arm} fresh-process retrieval with original creation metadata", True,
                  reopened.get(arm) == original, "e1-reopened.json", "Canonical record and comparison equality")


def regressions(output, manifest):
    xml = output / "pytest.xml"
    result = run_command(manifest, [
        "-m", "pytest", "-q", "-ra", "-p", "no:cacheprovider", "--basetemp", output.relative_to(ROOT) / "pytest-temp",
        "--junitxml", xml.relative_to(ROOT), *TEST_PATHS,
    ], output / "pytest.log")
    tests = list(ElementTree.parse(xml).iter("testcase")) if xml.is_file() else []
    matrix = []
    for condition, test, expected in TEST_CONDITIONS:
        cases = [item for item in tests if item.attrib["name"].split("[")[0] == test]
        passed = sum(not any(item.find(tag) is not None for tag in ("failure", "error", "skipped")) for item in cases)
        matrix.append({
            "condition": condition, "expected": expected,
            "observed": f"{passed}/{len(cases)} executed test cases passed" if cases else "No test case recorded",
            "status": "pass" if cases and passed == len(cases) else "fail",
            "evidence": f"pytest.xml · {test}", "method": "Focused software regression",
        })
    app_records = {}
    for arm, direct in read_json(output / "e1-canonical-records.json").items():
        name = direct["run"]["run_id"]
        paths = sorted((output / "pytest-temp").glob(f"*/analysis/runs/*/{name}.json"))
        matched = []
        for path in paths:
            app_run = read_json(path)["payload"]
            payload = {key: value for key, value in app_run.items() if key != "created_at"}
            matched.append(payload == direct["run"])
        app_records[arm] = {"run_id": name, "app_record_sha256": {path.relative_to(output).as_posix(): sha(path)
                                                                 for path in paths},
                            "compared": len(matched), "equal": sum(matched)}
        matrix.append({
            "condition": f"{arm.capitalize()} interactive and direct canonical payload equivalence",
            "expected": "At least one app-issued record with the same logical ID; all fields except creation time match.",
            "observed": f"{sum(matched)}/{len(matched)} app-issued records matched",
            "status": "pass" if matched and all(matched) else "fail",
            "evidence": "e1-app-record-equivalence.json", "method": "Canonical comparison against Streamlit regression records",
        })
    write_json(output / "e1-app-record-equivalence.json", app_records)
    write_csv(output / "e1-regression-matrix.csv", matrix)
    return {"exit_code": result.returncode, "test_cases": len(tests), "matrix_conditions": len(matrix),
            "matrix_passed": sum(row["status"] == "pass" for row in matrix),
            "log": "pytest.log", "junit": "pytest.xml", "checks": "e1-regression-matrix.csv"}


def evaluate(output, compare_to, with_tests):
    config = read_json(HERE / "t7_config.json")
    oracle = read_json(HERE / "oracle.json")
    archive = ROOT / "ML/survival_demo/data/raw" / ARCHIVE_NAME
    data = ROOT / "data"
    if not output.is_relative_to(data) or output == data:
        raise ValueError("Choose a fresh ignored directory under the repository's data/ directory.")
    if git("check-ignore", output.relative_to(ROOT).as_posix()) != output.relative_to(ROOT).as_posix():
        raise ValueError("Evaluation output must be ignored by Git.")
    output.mkdir(parents=True, exist_ok=False)
    os.environ["MPLCONFIGDIR"] = str(output / ".mpl-cache")
    packages = {}
    for name in ("matplotlib", "numpy", "pandas", "pytest", "streamlit", "lakehouse-poc"):
        try:
            packages[name] = version(name)
        except PackageNotFoundError:
            packages[name] = None
    manifest = {
        "schema_version": 1, "started_utc": now(), "argv": [sys.executable, *sys.orig_argv[1:]], "cwd": ".",
        "python": sys.version, "platform": platform.platform(), "architecture": platform.machine(),
        "git_version": git("--version"), "packages": packages, "config": config,
        "archive": {"path": archive.relative_to(ROOT).as_posix(), "expected_sha256": oracle["archive_sha256"]},
        "script_and_reference_sha256": {path.name: sha(path) for path in sorted(HERE.iterdir()) if path.is_file()},
        "independent_review": {"status": "pending", "scope": "Human verification of real and synthetic reference cases"},
        "commands": [], "failures": [],
    }
    matrix = []

    def check(condition, expected, observed, evidence, method="Direct experimental comparison"):
        passed = canonical_json(expected) == canonical_json(observed)
        matrix.append({"condition": condition, "expected": expected, "observed": observed,
                       "status": "pass" if passed else "fail", "evidence": evidence, "method": method})
        if not passed:
            manifest["failures"].append(condition)

    def stage(name, action):
        try:
            return action()
        except Exception:
            manifest["failures"].append(name)
            (output / f"failure-{name}.txt").write_text(traceback.format_exc(), encoding="utf-8")
            return None

    try:
        config_digest = digest(config)
        manifest["config_digest"] = config_digest
        if config_digest != CONFIG_DIGEST:
            raise ValueError("Evaluation configuration differs from the pinned T7 definition.")
        manifest["source"] = frozen_identity(config["frozen_revision"])
        actual_hash = sha(archive)
        manifest["archive"]["sha256"] = actual_hash
        if actual_hash != oracle["archive_sha256"]:
            raise ValueError("The archive hash does not match the T7 oracle.")
        dataset = load_luad_archive(archive, expected_sha256=oracle["archive_sha256"])
        ref_check = run_command(manifest, [HERE.relative_to(ROOT) / "check_reference.py"], output / "check-reference.log")
        raw_groups, reference_rows, unlinked = read_raw(archive, oracle["real"]["patient_id"])
        write_json(output / "raw-reference.json", {
            "archive_sha256": actual_hash, "members": ["clinical.tsv", "follow_up.tsv"], "roster": len(raw_groups),
            "real_patient_id": oracle["real"]["patient_id"], "real_rows": reference_rows, "unlinked_rows": unlinked,
        })
        check("E1 existing raw-TSV oracle command", 0, ref_check.returncode, "check-reference.log",
              "Independent parser code path")
        check("E2 raw roster size versus pinned oracle", oracle["clinical_patients"], len(raw_groups), "raw-reference.json")
        stage("e1", lambda: run_e1(output, dataset, oracle, reference_rows, check, manifest))
        e2 = stage("e2", lambda: run_e2(output, dataset, oracle, config, raw_groups, check))
        if e2 is not None:
            summaries, transitions, intervals, manifest["generations"] = e2
            stage("report", lambda: write_report(output, summaries, transitions, intervals))
            stage("plots", lambda: plot_results(output, summaries, intervals))
        if with_tests:
            result = stage("pytest", lambda: regressions(output, manifest))
            manifest["focused_regression"] = result
            if result and (result["exit_code"] or result["matrix_conditions"] != result["matrix_passed"]):
                manifest["failures"].append("Focused software regression")
        else:
            manifest["focused_regression"] = {"status": "not requested in this run"}
        check("Frozen source identity after execution", manifest["source"], frozen_identity(config["frozen_revision"]),
              "run-manifest.json")
    except Exception:
        manifest["failures"].append("preflight_or_execution")
        (output / "failure-preflight_or_execution.txt").write_text(traceback.format_exc(), encoding="utf-8")

    write_json(output / "checks.json", matrix)
    e1 = [row for row in matrix if row["condition"].startswith(("E1", "Real", "Synthetic", "Fresh-process"))]
    write_json(output / "e1-correctness.json", e1)
    if e1:
        write_csv(output / "e1-correctness.csv", [
            {**row, "expected": canonical_json(row["expected"]), "observed": canonical_json(row["observed"])} for row in e1
        ])
    manifest["checks"] = {"pass": sum(row["status"] == "pass" for row in matrix),
                          "fail": sum(row["status"] == "fail" for row in matrix)}
    manifest["canonical_files"] = {name: sha(output / name) for name in CANONICAL_FILES if (output / name).is_file()}
    if compare_to:
        previous = read_json(compare_to / "run-manifest.json")
        differences = [name for name in CANONICAL_FILES if not (compare_to / name).is_file()
                       or manifest["canonical_files"].get(name) != sha(compare_to / name)
                       or previous["canonical_files"].get(name) != sha(compare_to / name)]
        if manifest.get("generations") != previous.get("generations"):
            differences.append("Cohort generation identities")
        if previous["status"] != "complete":
            differences.append("Prior run did not complete successfully")
        manifest["reproduction"] = {"comparison_directory": str(compare_to), "files_requested": len(CANONICAL_FILES),
                                    "differences": differences}
        if differences:
            manifest["failures"].append("Clean-directory canonical comparison")
    manifest["status"] = "checks_failed" if manifest["failures"] else "complete"
    manifest["completed_utc"] = now()
    manifest["output_sha256"] = {
        path.relative_to(output).as_posix(): sha(path) for path in sorted(output.rglob("*"))
        if path.is_file() and path.relative_to(output).parts[0] not in {".mpl-cache", "pytest-temp"}
    }
    write_json(output / "run-manifest.json", manifest)
    print(canonical_json({"status": manifest["status"], "checks": manifest["checks"], "failures": manifest["failures"],
                          "manifest": str(output / "run-manifest.json")}))
    return 1 if manifest["failures"] else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    task = parser.add_mutually_exclusive_group(required=True)
    task.add_argument("--output", type=Path, help="New ignored directory under repository data/.")
    task.add_argument("--reopen", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--with-tests", action="store_true", help="Run the focused core and Streamlit regressions.")
    parser.add_argument("--compare-to", type=Path, help="Compare canonical evidence with a previous completed run.")
    args = parser.parse_args()
    if args.reopen:
        root = args.reopen.resolve()
        write_json(root / "e1-reopened.json", reopen(root, read_json(root / "e1-index.json")))
        return 0
    return evaluate(args.output.resolve(), args.compare_to.resolve() if args.compare_to else None, args.with_tests)


if __name__ == "__main__":
    sys.exit(main())
