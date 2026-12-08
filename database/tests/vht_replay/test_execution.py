from dataclasses import replace

import pytest

from lakehouse_poc.vht_replay.execution import (
    MAX_180_DAYS, NO_AGE_LIMIT, ComparisonSelector, ComparisonStatus, ExecutionRejected,
    Reason, compare, execute, prepare_request, resolve,
)
from lakehouse_poc.vht_replay.observations import (
    LUAD, PatientHistory, PatientKey, SourceRef, normalize_observation, synthetic_history,
)
from lakehouse_poc.vht_replay.records import AnalysisStore, RecordError, WriterBusy
from lakehouse_poc.vht_replay.state import StateSelector, project


def at(history, day, arrival=None):
    return project(StateSelector.for_history(history, day, arrival), history)


def sample(rows, cohort=LUAD):
    patient = PatientKey(cohort, "TCGA-XX-0001")
    observations = tuple(normalize_observation(patient, SourceRef("archive", "follow_up.tsv", i, str(i)), day, value)
                         for i, (day, value) in enumerate(rows, 2))
    return PatientHistory(patient, "archive", observations)


@pytest.mark.parametrize("rows,reason", [
    ([], Reason.MISSING),
    ([("-1", "TF-Tumor Free"), ("'--", "Unexpected")], Reason.MISSING),
    ([("20", "'--"), ("21", "Unexpected")], Reason.INCOMPATIBLE),
    ([("20", "TF-Tumor Free"), ("20", "WT-With Tumor")], Reason.CONFLICT),
    ([("20", "TF-Tumor Free"), ("20", "WT-With Tumor"), ("21", "Unexpected")], Reason.INCOMPATIBLE),
    ([("20", "TF-Tumor Free"), ("21", "Unexpected")], Reason.STALE),
])
def test_eligibility_precedence_and_no_future_inputs(rows, reason):
    history = sample([*rows, ("251", "WT-With Tumor")])
    state = at(history, 250)
    decision = resolve(state, MAX_180_DAYS)
    assert decision.primary_reason == reason
    assert not decision.eligible and decision.resolved_inputs is None
    assert all(obs.day <= 250 for obs in state.observations)
    with pytest.raises(ExecutionRejected, match=reason):
        prepare_request(state, MAX_180_DAYS)


def test_unsupported_cohort_and_recency_boundary(luad):
    assert resolve(at(sample([("2", "Unexpected")], "TCGA-LUSC"), 4), NO_AGE_LIMIT).primary_reason == Reason.UNSUPPORTED
    history = luad.histories["TCGA-05-5420"]
    assert resolve(at(history, 211), MAX_180_DAYS).eligible
    assert resolve(at(history, 212), MAX_180_DAYS).primary_reason == Reason.STALE
    assert resolve(at(history, 365), NO_AGE_LIMIT).resolved_inputs.observed_day == 31
    assert resolve(at(history, 365), NO_AGE_LIMIT).details["missing_ids"]


def test_execution_rejects_stale_request_policy_patient_and_build(luad, tmp_path):
    history = luad.histories["TCGA-05-5420"]
    first = at(history, 31)
    request = prepare_request(first, NO_AGE_LIMIT)
    with pytest.raises(ExecutionRejected, match="active eligible state"):
        execute(request, at(history, 457).selector, history, NO_AGE_LIMIT)
    with pytest.raises(ExecutionRejected, match="active eligible state"):
        execute(request, first.selector, history, MAX_180_DAYS)
    with pytest.raises(ExecutionRejected, match="patient, revision and clock"):
        execute(request, first.selector, luad.histories["TCGA-05-5425"], NO_AGE_LIMIT)
    store = AnalysisStore(tmp_path)
    with pytest.raises(ExecutionRejected, match="versions"):
        store.issue(replace(request, artifact_digest="wrong-build"), first.selector, history, NO_AGE_LIMIT, dataset=luad)
    assert len(list((tmp_path / "execution_errors").glob("*.json"))) == 1
    assert store.list_runs(history.patient_key) == []


def test_real_issued_record_and_comparison_survive_reopen(luad, oracle, tmp_path):
    expected = oracle["real"]
    history = luad.histories[expected["patient_id"]]
    state = at(history, expected["issue_day"])
    request = prepare_request(state, NO_AGE_LIMIT)
    store = AnalysisStore(tmp_path)
    run = store.issue(request, state.selector, history, NO_AGE_LIMIT, dataset=luad)
    assert run["output"] == expected["output"]
    assert [row["source_ref"]["row"] for row in run["issued_state"]["observations"]] == [1479]
    assert run["request"]["input_observation_ids"] == [state.observations[0].observation_id]
    path = next(tmp_path.glob("runs/*/*.json"))
    original_bytes = path.read_bytes()
    reopened = AnalysisStore(tmp_path)
    assert reopened.list_runs(history.patient_key) == [run]
    assert reopened.issue(request, state.selector, history, NO_AGE_LIMIT) == run
    assert len(list((tmp_path / "manifests").glob("*.json"))) == 1
    assert len(list((tmp_path / "evidence").glob("*.json"))) == 1
    hidden = ComparisonSelector(at(history, 365).selector)
    unavailable = reopened.evaluate(run["run_id"], history, hidden)
    assert unavailable["status"] == ComparisonStatus.NOT_VISIBLE and unavailable["agreement"] is None
    matched = ComparisonSelector(at(history, expected["target_day"]).selector)
    comparison = reopened.evaluate(run["run_id"], history, matched)
    assert comparison["target_label"] == expected["target"]
    assert comparison["target_day"] == expected["target_day"]
    assert comparison["gap_days"] == expected["gap_days"]
    assert comparison["agreement"] == expected["agreement"]
    assert {row["source_ref"]["row"] for row in comparison["target_observations"]} == {1480, 1482}
    assert reopened.evaluate(run["run_id"], history, matched) == comparison
    assert len(reopened.list_evaluations(history.patient_key, run["run_id"])) == 2
    assert path.read_bytes() == original_bytes
    assert reopened.get_run(history.patient_key, run["run_id"]) == run
    with pytest.raises(FileNotFoundError):
        reopened.get_run(luad.histories["TCGA-05-5425"].patient_key, run["run_id"])


def test_core_reconciles_first_usable_day_reference(luad, oracle):
    counts = dict.fromkeys(("issued", "matched", "agreements"), 0)
    for history in luad.histories.values():
        last_day = max((obs.day for obs in history.observations if obs.day is not None), default=0)
        reviewed = at(history, last_day)
        first = next((day for day in reviewed.status_days if day.label is not None), None)
        if first is None:
            continue
        initial = at(history, first.day)
        run = execute(prepare_request(initial, NO_AGE_LIMIT), initial.selector, history, NO_AGE_LIMIT)
        result = compare(run, history, ComparisonSelector(reviewed.selector, full_reviewed_extract=True))
        counts["issued"] += 1
        counts["matched"] += result["status"] == ComparisonStatus.MATCHED
        counts["agreements"] += result["agreement"] is True
    assert counts == oracle["first_usable_day_arm"]


def test_strict_later_target_conflict_and_full_extract():
    history = sample([("10", "TF-Tumor Free"), ("12", "TF-Tumor Free"), ("12", "WT-With Tumor"),
                      ("14", "'--"), ("16", "WT-With Tumor")])
    state = at(history, 10)
    run = execute(prepare_request(state, NO_AGE_LIMIT), state.selector, history, NO_AGE_LIMIT)
    with pytest.raises(ValueError, match="precedes issuance"):
        compare(run, history, ComparisonSelector(at(history, 9).selector))
    with pytest.raises(ValueError, match="through the last recorded day"):
        compare(run, history, ComparisonSelector(at(history, 14).selector, full_reviewed_extract=True))
    result = compare(run, history, ComparisonSelector(at(history, 16).selector, full_reviewed_extract=True))
    assert result["target_day"] == 16
    assert [day["day"] for day in result["skipped_conflicts"]] == [12]
    final = at(history, 16)
    issued_last = execute(prepare_request(final, NO_AGE_LIMIT), final.selector, history, NO_AGE_LIMIT)
    no_target = compare(issued_last, history, ComparisonSelector(final.selector, full_reviewed_extract=True))
    assert no_target["status"] == ComparisonStatus.NONE_IN_EXTRACT and no_target["agreement"] is None


def test_fixture_correction_changes_evaluation_without_changing_run(oracle, tmp_path):
    expected = oracle["synthetic"]
    history = synthetic_history()
    issue = at(history, expected["issue_day"], expected["issue_arrival"])
    store = AnalysisStore(tmp_path)
    run = store.issue(prepare_request(issue, NO_AGE_LIMIT), issue.selector, history, NO_AGE_LIMIT)
    assert run["output"] == expected["output"]
    visible = at(history, expected["target_day"], expected["first_target_arrival"])
    initial = store.evaluate(run["run_id"], history, ComparisonSelector(visible.selector))
    corrected = at(history, expected["target_day"], expected["corrected_target_arrival"])
    revision = store.evaluate(run["run_id"], history, ComparisonSelector(corrected.selector))
    assert initial["target_label"] == expected["first_target"] and initial["agreement"] is expected["first_agreement"]
    assert revision["target_label"] == expected["corrected_target"] and revision["agreement"] is expected["corrected_agreement"]
    assert initial["evaluation_id"] != revision["evaluation_id"]
    assert initial["target_observation_ids"] != revision["target_observation_ids"]
    assert store.get_run(history.patient_key, run["run_id"]) == run
    assert len(store.list_evaluations(history.patient_key, run["run_id"])) == 2


def test_lock_contention_and_failed_atomic_write_can_retry(tmp_path, monkeypatch):
    from lakehouse_poc.vht_replay import records

    history = synthetic_history()
    state = at(history, 10, 1)
    request = prepare_request(state, NO_AGE_LIMIT)
    store = AnalysisStore(tmp_path, lock_timeout=0)
    with records._writer_lock(tmp_path, 0):
        assert '"host"' in (tmp_path / ".writer.lock").read_text(encoding="utf-8")
        with pytest.raises(WriterBusy, match="publisher is busy"):
            store.issue(request, state.selector, history, NO_AGE_LIMIT)
        assert store.list_runs(history.patient_key) == []
    original_replace = records.os.replace

    def fail_run(source, destination):
        if "runs" in destination.parts:
            raise OSError("simulated interrupted commit")
        return original_replace(source, destination)

    with monkeypatch.context() as patch:
        patch.setattr(records.os, "replace", fail_run)
        with pytest.raises(OSError, match="interrupted commit"):
            store.issue(request, state.selector, history, NO_AGE_LIMIT)
    assert not list(tmp_path.rglob("*.part"))
    assert not (tmp_path / ".writer.lock").exists()
    assert store.list_runs(history.patient_key) == []
    run = store.issue(request, state.selector, history, NO_AGE_LIMIT)
    assert store.issue(request, state.selector, history, NO_AGE_LIMIT) == run
    path = next(tmp_path.glob("runs/*/*.json"))
    path.write_text(path.read_text(encoding="utf-8").replace('"output":"tumor_free"', '"output":"with_tumor"'),
                    encoding="utf-8")
    with pytest.raises(RecordError, match="Invalid or unsupported"):
        store.get_run(history.patient_key, run["run_id"])
