"""Direct E1 reference-case executions against the frozen replay APIs."""

from dataclasses import asdict, replace
from datetime import datetime
import json

from lakehouse_poc.vht_replay.cohort import Operation, ReplaySpec, replay_batch
from lakehouse_poc.vht_replay.execution import (
    ENDPOINT, MAX_180_DAYS, NO_AGE_LIMIT, ComparisonSelector, ExecutionRejected,
    artifact_digest, execute, prepare_request, resolve,
)
from lakehouse_poc.vht_replay.identity import canonical_json, digest
from lakehouse_poc.vht_replay.observations import PatientHistory, PatientKey, synthetic_history
from lakehouse_poc.vht_replay.records import AnalysisStore
from lakehouse_poc.vht_replay.state import StateSelector, project


def at(history, day, arrival=None):
    return project(StateSelector.for_history(history, day, arrival), history)


def rows(state):
    return sorted(obs.source_ref.row for obs in state.observations)


def run_path(root, run_id):
    path, = (root / "runs").glob(f"*/{run_id}.json")
    return path


def issue(store, history, state, expected_output, check, prefix, dataset=None):
    request = prepare_request(state, NO_AGE_LIMIT)
    run = store.issue(request, state.selector, history, NO_AGE_LIMIT, dataset=dataset)
    body = {key: value for key, value in run.items() if key != "created_at"}
    evidence = run_path(store.root, run["run_id"]).relative_to(store.root.parent).as_posix()
    check(f"{prefix} issued payload", {
        "output": expected_output, "endpoint": ENDPOINT, "issued_state": asdict(state),
        "input_label": expected_output, "input_age": 0, "input_day": state.selector.event_cutoff_day,
        "inputs": list(state.observation_ids), "source": history.source_digest,
        "artifact": artifact_digest(), "policy": NO_AGE_LIMIT.key,
        "request_identity": True, "run_identity": True, "utc_creation": True,
    }, {
        "output": run["output"], "endpoint": run["endpoint"], "issued_state": run["issued_state"],
        "input_label": run["request"]["inputs"]["label"], "input_age": run["request"]["inputs"]["age_days"],
        "input_day": run["request"]["inputs"]["observed_day"], "inputs": run["request"]["input_observation_ids"],
        "source": run["request"]["source_digest"], "artifact": run["request"]["artifact_digest"],
        "policy": run["request"]["policy_key"],
        "request_identity": run["request_id"] == digest({
            key: value for key, value in run["request"].items() if key != "request_id"
        }),
        "run_identity": run["run_id"] == digest({"schema_version": run["schema_version"], "request_id": run["request_id"]}),
        "utc_creation": datetime.fromisoformat(run["created_at"]).utcoffset().total_seconds() == 0,
    }, evidence)
    reordered = replace(history, observations=tuple(reversed(history.observations)))
    rebuilt = execute(request, state.selector, reordered, NO_AGE_LIMIT)
    check(f"{prefix} canonical payload excluding creation time", digest(body), digest(rebuilt), evidence,
          "Direct execution with reordered recorded source rows where applicable")
    spec = ReplaySpec(history.patient_key.cohort_id, (state.selector.event_cutoff_day,), (NO_AGE_LIMIT,),
                      Operation.ISSUE, arrival_cutoff=state.selector.arrival_cutoff)
    batch = replay_batch(spec, [history])["patient_results"][0]["rows"][0]
    check(f"{prefix} interactive store and batch shared fields",
          {"state_id": state.state_id, "supporting_ids": list(request.input_observation_ids),
           "forecast": {"output": run["output"], "endpoint": run["endpoint"],
                        "input_fingerprint": request.input_fingerprint,
                        "input_observation_ids": list(request.input_observation_ids)}},
          {key: batch[key] for key in ("state_id", "supporting_ids", "forecast")}, evidence,
          "Direct record-store issuance and cohort kernel")
    return request, run


def real_case(root, dataset, ref, raw_rows, check):
    history = dataset.histories[ref["patient_id"]]
    store = AnalysisStore(root / "real-records")
    normalized_rows = [
        [obs.source_ref.row, obs.raw_day, obs.raw_value, obs.source_ref.follow_up_id]
        for obs in history.observations
    ]
    check("Real raw reference and normalized provenance", {"raw": ref["rows"], "normalized": ref["rows"]},
          {"raw": raw_rows, "normalized": normalized_rows}, "raw-reference.json",
          "Independent TSV extraction and frozen normalizer")
    expected_states = [
        (30, None, None, None, "missing_dated_evidence", [], []),
        (31, "tumor_free", 0, 31, "eligible", [1479], []),
        (180, "tumor_free", 149, 31, "eligible", [1479], []),
        (211, "tumor_free", 180, 31, "eligible", [1479], []),
        (212, "tumor_free", 181, 31, "stale_input", [1479], []),
        (245, "tumor_free", 214, 31, "stale_input", [1479], [1481]),
        (365, "tumor_free", ref["stale_age"], 31, "stale_input", [1479], [1481]),
        (457, "with_tumor", 0, 457, "eligible", [1480, 1482], [1481]),
    ]
    for day, label, age, supporting_day, restriction, supports, missing in expected_states:
        state = at(history, day)
        evidence = state.status_evidence
        by_id = {obs.observation_id: obs.source_ref.row for obs in state.observations}
        check(f"Real day {day}", {
            "label": label, "age": age, "support_day": supporting_day,
            "max_180": restriction, "unlimited": "eligible" if label else "missing_dated_evidence",
            "support_rows": supports, "missing_rows": missing, "visible_rows": sorted(supports + missing +
                                                                                      ([1479] if day == 457 else [])),
        }, {
            "label": evidence.candidate_label, "age": evidence.age_days, "support_day": evidence.latest_day,
            "max_180": resolve(state, MAX_180_DAYS).primary_reason,
            "unlimited": resolve(state, NO_AGE_LIMIT).primary_reason,
            "support_rows": sorted(by_id[key] for key in evidence.contributing_ids),
            "missing_rows": sorted(by_id[key] for key in evidence.missing_ids), "visible_rows": rows(state),
        }, "e1-correctness.json")

    start = at(history, ref["issue_day"])
    request, run = issue(store, history, start, ref["output"], check, "Real", dataset)
    run_id = run["run_id"]
    path = run_path(store.root, run_id)
    original = path.read_bytes()
    duplicate = store.issue(request, start.selector, history, NO_AGE_LIMIT)
    check("Real repeat submit", {"same_record": True, "committed_runs": 1},
          {"same_record": duplicate == run and path.read_bytes() == original,
           "committed_runs": len(store.list_runs(history.patient_key))}, path.relative_to(root).as_posix())
    comparisons = []
    for day, status, target, gap, agreement, target_rows in (
        (ref["stale_cutoff"], "no_later_usable_record_visible", None, None, None, []),
        (ref["target_day"], "matched", ref["target"], ref["gap_days"], ref["agreement"], [1480, 1482]),
    ):
        selector = at(history, day).selector
        result = store.evaluate(run_id, history, ComparisonSelector(selector))
        comparisons.append(result)
        check(f"Real comparison through day {day}", {
            "status": status, "target_day": day if target else None, "target_label": target, "gap_days": gap,
            "agreement": agreement, "source_rows": target_rows, "distinct_provenance": len(target_rows),
        }, {
            **{key: result[key] for key in ("status", "target_day", "target_label", "gap_days", "agreement")},
            "source_rows": sorted(obs["source_ref"]["row"] for obs in result["target_observations"]),
            "distinct_provenance": len(set(result["target_observation_ids"])),
        }, f"real-records/evaluations/{run_id}/{result['evaluation_id']}.json")
    rewind = at(history, ref["issue_day"])
    check("Real rewind and unchanged record", {"state": start.state_id, "record_and_bytes_unchanged": True},
          {"state": rewind.state_id, "record_and_bytes_unchanged": (
              store.get_run(history.patient_key, run_id) == run and path.read_bytes() == original
          )}, path.relative_to(root).as_posix())
    return history.patient_key, run, comparisons


def synthetic_case(root, ref, check):
    history = synthetic_history()
    store = AnalysisStore(root / "synthetic-records")
    check("Synthetic identity and clock", [ref["patient_id"], "simulated_arrival"],
          [history.patient_key.patient_id, history.clock], "e1-correctness.json")
    for day, arrival, source_rows, label, reason in (
        (10, 0, [], None, "missing_dated_evidence"),
        (10, 1, [1], "tumor_free", "eligible"),
        (10, 2, [1, 2], "tumor_free", "eligible"),
        (5, 2, [2], "with_tumor", "eligible"),
        (10, 3, [1, 2], "tumor_free", "eligible"),
        (20, 3, [1, 2, 3], "with_tumor", "eligible"),
        (20, 4, [1, 2, 4], "tumor_free", "eligible"),
        (25, 5, [1, 2, 4, 5], "tumor_free", "eligible"),
        (25, 6, [1, 2, 4, 5, 6], None, "latest_known_day_conflict"),
    ):
        state = at(history, day, arrival)
        check(f"Synthetic day {day}, arrival {arrival}", [source_rows, label, reason],
              [rows(state), state.status_evidence.candidate_label, resolve(state, NO_AGE_LIMIT).primary_reason],
              "e1-correctness.json")
    initial = at(history, ref["issue_day"], ref["issue_arrival"])
    _, run = issue(store, history, initial, ref["output"], check, "Synthetic")
    run_id = run["run_id"]
    path = run_path(store.root, run_id)
    original = path.read_bytes()
    comparisons = []
    for arrival, label, agreement, row in (
        (ref["first_target_arrival"], ref["first_target"], ref["first_agreement"], 3),
        (ref["corrected_target_arrival"], ref["corrected_target"], ref["corrected_agreement"], 4),
    ):
        target = at(history, ref["target_day"], arrival)
        result = store.evaluate(run_id, history, ComparisonSelector(target.selector))
        comparisons.append(result)
        check(f"Synthetic comparison at arrival {arrival}",
              ["matched", ref["target_day"], label, ref["target_day"] - ref["issue_day"], agreement, [row], arrival],
              [result["status"], result["target_day"], result["target_label"], result["gap_days"],
               result["agreement"], [obs["source_ref"]["row"] for obs in result["target_observations"]],
               result["evaluation_selector"]["state"]["arrival_cutoff"]],
              f"synthetic-records/evaluations/{run_id}/{result['evaluation_id']}.json")
    current = at(history, ref["conflict_day"], ref["conflict_arrival"])
    deliveries = history.deliveries
    redelivered = PatientHistory(history.patient_key, deliveries=(*deliveries, deliveries[-1]))
    check("Synthetic duplicate delivery", [True, len(deliveries), ref["active_rows_after_duplicate"]],
          [current == at(redelivered, ref["conflict_day"], ref["conflict_arrival"]),
           len(redelivered.deliveries), len(current.observations)], "e1-correctness.json")
    try:
        prepare_request(current, NO_AGE_LIMIT)
    except ExecutionRejected as exc:
        blocked = str(exc)
    else:
        blocked = None
    check("Synthetic conflict blocks a request and preserves the original forecast",
          ["Computation ineligible (latest_known_day_conflict).", True, 2, 2],
          [blocked, path.read_bytes() == original, len({item["evaluation_id"] for item in comparisons}),
           len({tuple(item["target_observation_ids"]) for item in comparisons})], path.relative_to(root).as_posix())
    return history.patient_key, run, comparisons


def reopen(root, index):
    """Read E1 records from a fresh process without creating further records."""
    records = {}
    for name, item in index.items():
        store = AnalysisStore(root / f"{name}-records")
        key = PatientKey(**item["patient_key"])
        run_id = item["run_id"]
        records[name] = {"run": store.get_run(key, run_id), "evaluations": store.list_evaluations(key, run_id)}
    return records


def canonical_records(records):
    return {
        name: {**item, "run": {key: value for key, value in item["run"].items() if key != "created_at"}}
        for name, item in records.items()
    }


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path, value):
    path.write_text(canonical_json(value) + "\n", encoding="utf-8")
