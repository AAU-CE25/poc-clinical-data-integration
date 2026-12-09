from dataclasses import replace

import pytest

from lakehouse_poc.vht_replay import cohort, records
from lakehouse_poc.vht_replay.cohort import (
    CohortInput, CohortStore, CutoffRule, Operation, ReplaySpec, eligibility_pairs, replay_batch, summarize,
)
from lakehouse_poc.vht_replay.execution import MAX_180_DAYS, NO_AGE_LIMIT, Reason
from lakehouse_poc.vht_replay.identity import canonical_json, digest
from lakehouse_poc.vht_replay.observations import (
    FIXTURE_COHORT, LUAD, Delivery, LuadImport, PatientHistory, PatientKey, SourceRef, normalize_observation,
)


def test_frozen_roster_and_multiple_cutoffs_and_policies(luad, oracle):
    histories = tuple(luad.histories.values())
    spec = ReplaySpec(LUAD, (365, 180), (MAX_180_DAYS, NO_AGE_LIMIT))
    batch = replay_batch(spec, histories)
    equivalent = ReplaySpec(LUAD, (180, 365, 180), (NO_AGE_LIMIT, MAX_180_DAYS))
    assert replay_batch(equivalent, reversed(histories)) == batch
    patients = batch["patient_results"]
    assert len(patients) == oracle["clinical_patients"] == len({p["patient_key"]["patient_id"] for p in patients})
    assert batch["result_row_count"] == 585 * 2 * 2
    assert all("forecast" not in row and "comparison" not in row for patient in patients for row in patient["rows"])
    empty = next(patient for patient in patients if not luad.histories[patient["patient_key"]["patient_id"]].observations)
    assert all(row["reason"] == Reason.MISSING and not row["observation_ids"] for row in empty["rows"])
    example = next(p for p in patients if p["patient_key"]["patient_id"] == oracle["real"]["patient_id"])
    rows = {(row["cutoff_day"], row["policy_key"]): row for row in example["rows"]}
    assert rows[180, MAX_180_DAYS.key]["age_days"] == 149 and rows[180, MAX_180_DAYS.key]["eligible"]
    assert rows[365, MAX_180_DAYS.key]["reason"] == Reason.STALE
    assert rows[365, NO_AGE_LIMIT.key]["eligible"]
    assert rows[365, NO_AGE_LIMIT.key]["observation_ids"] == rows[365, MAX_180_DAYS.key]["observation_ids"]
    for item in summarize(spec, patients):
        assert item["patients"] == sum(item["evidence_classes"].values()) == 585
        assert item["eligible"] + item["ineligible"] == 585
        assert item["ineligible"] == sum(item["reasons"].values())
    assert eligibility_pairs(patients, 365, NO_AGE_LIMIT.key, MAX_180_DAYS.key)["TCGA-05-5420"] == (True, False)


def test_real_issue_and_evaluation_operations_and_reference_arm(luad, oracle):
    histories = tuple(luad.histories.values())
    issuance = ReplaySpec(LUAD, (180, 365), (NO_AGE_LIMIT, MAX_180_DAYS), Operation.ISSUE)
    evaluation = replace(issuance, operation=Operation.EVALUATE)
    issued = replay_batch(issuance, histories)["patient_results"]
    reviewed = replay_batch(evaluation, histories)["patient_results"]
    for before, after in zip(issued, reviewed, strict=True):
        for issued_row, evaluated_row in zip(before["rows"], after["rows"], strict=True):
            assert "comparison" not in issued_row
            assert issued_row == {key: value for key, value in evaluated_row.items() if key != "comparison"}
    for group in summarize(evaluation, reviewed):
        counts = group["evaluation"]
        assert group["eligible"] == group["issued"] == counts["targets"] + counts["without_target"]
        assert counts["targets"] == counts["agreements"] + counts["disagreements"] == len(counts["gap_days"])
        assert all(gap > 0 for gap in counts["gap_days"])
    arm = ReplaySpec(LUAD, (), (NO_AGE_LIMIT,), Operation.EVALUATE, CutoffRule.FIRST_USABLE)
    reference = replay_batch(arm, histories)["patient_results"]
    summary, = summarize(arm, reference)
    expected = oracle["first_usable_day_arm"]
    assert summary["patients"] == oracle["clinical_patients"]
    assert summary["issued"] == expected["issued"]
    assert summary["evaluation"]["targets"] == expected["matched"]
    assert summary["evaluation"]["agreements"] == expected["agreements"]
    assert sum(patient["rows"][0]["cutoff_day"] is None for patient in reference) == 585 - expected["issued"]


def fixture_history(patient_id, *, correction=False):
    key = PatientKey(FIXTURE_COHORT, patient_id)
    first = normalize_observation(key, SourceRef(None, "controlled-cohort", 1, "baseline"), "10", "TF-Tumor Free")
    later = normalize_observation(key, SourceRef(None, "controlled-cohort", 2, "target"), "20", "WT-With Tumor")
    deliveries = [Delivery(f"{patient_id}-1", 1, "add", first), Delivery(f"{patient_id}-2", 2, "add", later)]
    if correction:
        corrected = normalize_observation(key, SourceRef(None, "controlled-cohort", 3, "correction"), "20", "TF-Tumor Free")
        deliveries.append(Delivery(f"{patient_id}-3", 3, "correct", corrected, later.observation_id))
    return PatientHistory(key, deliveries=tuple(deliveries))


def test_selective_replay_restart_immutable_and_equal_to_full(tmp_path, monkeypatch):
    spec = ReplaySpec(FIXTURE_COHORT, (10, 365), (NO_AGE_LIMIT, MAX_180_DAYS), Operation.EVALUATE, arrival_cutoff=3)
    inputs = CohortInput(FIXTURE_COHORT, tuple(fixture_history(patient) for patient in ("keep", "edit", "remove")))
    store = CohortStore(tmp_path / "selective")
    base = store.run(spec, inputs)
    base_file = next((store.root / "cohort_generations").glob("*.json"))
    pristine = base_file.read_bytes()
    target = CohortInput(FIXTURE_COHORT, (fixture_history("new"), fixture_history("keep"), fixture_history("edit", correction=True)))
    original_batch = cohort.replay_batch
    calls = []

    def observe(spec, inputs):
        calls.append([patient.patient_key.patient_id for patient in inputs])
        return original_batch(spec, inputs)

    with monkeypatch.context() as patch:
        patch.setattr(cohort, "replay_batch", observe)
        selective = store.run(spec, target, base_generation_id=base["generation_id"])
        again = CohortStore(store.root).run(spec, replace(target, histories=tuple(reversed(target.histories))))
        assert calls == [["edit", "new"]] and again == selective
    rebuilt = CohortStore(tmp_path / "full").run(spec, target)
    assert selective["generation_id"] == rebuilt["generation_id"]
    assert selective["results_digest"] == rebuilt["results_digest"]
    assert canonical_json(selective["results"]) == canonical_json(rebuilt["results"])
    assert selective["replay"] == {"base_generation_id": base["generation_id"], "invalidated": False,
                                    "processed": 2, "reused": 1, "added": 1, "changed": 1, "removed": 1}
    edited = next(p for p in selective["results"]["patients"] if p["patient_key"]["patient_id"] == "edit")
    assert len(edited["rows"]) == 4
    assert {row["comparison"]["target_label"] for row in edited["rows"]
            if row["comparison"] and row["comparison"]["target_day"] is not None} == {"tumor_free"}
    assert base_file.read_bytes() == pristine
    assert CohortStore(store.root).get_generation(base["generation_id"]) == base
    assert len(CohortStore(store.root).list_generations(FIXTURE_COHORT)) == 2


def test_spec_and_implementation_changes_invalidate(tmp_path, monkeypatch):
    inputs = CohortInput(FIXTURE_COHORT, (fixture_history("fixture"),))
    spec = ReplaySpec(FIXTURE_COHORT, (10,), (NO_AGE_LIMIT,), arrival_cutoff=3)
    store = CohortStore(tmp_path)
    base = store.run(spec, inputs)
    for changed in (replace(spec, cutoffs=(11,)), replace(spec, policies=(MAX_180_DAYS,)),
                    replace(spec, operation=Operation.ISSUE), replace(spec, arrival_cutoff=2)):
        invalidated = store.run(changed, inputs, base_generation_id=base["generation_id"])
        assert invalidated["replay"]["invalidated"] and invalidated["replay"]["processed"] == 1
        assert invalidated["replay"]["reused"] == 0
    monkeypatch.setattr(cohort, "COHORT_VERSION", "cohort-replay@test-build")
    with pytest.raises(ValueError, match="implementation"):
        replay_batch(spec, inputs.histories)
    new_build = replace(spec, versions=cohort.implementation_versions())
    assert store.run(new_build, inputs, base_generation_id=base["generation_id"])["replay"]["invalidated"]


def test_changed_archive_location_reuses_stable_patient_results(tmp_path, luad):
    legacy = luad.histories["TCGA-05-5420"]
    new_digest = "f" * 64
    moved = replace(legacy, source_digest=new_digest,
                    observations=tuple(replace(obs, source_ref=replace(obs.source_ref, archive_sha256=new_digest,
                                                                         row=obs.source_ref.row + 20))
                                       for obs in legacy.observations))
    original = CohortInput.from_luad(LuadImport(luad.archive_sha256, {legacy.patient_key.patient_id: legacy}, ()))
    repacked = CohortInput.from_luad(LuadImport(new_digest, {moved.patient_key.patient_id: moved}, ()))
    spec = ReplaySpec(LUAD, (31,), (NO_AGE_LIMIT,), Operation.EVALUATE)
    store = CohortStore(tmp_path / "selective")
    base = store.run(spec, original)
    later = store.run(spec, repacked, base_generation_id=base["generation_id"])
    rebuilt = CohortStore(tmp_path / "full").run(spec, repacked)
    assert later["manifest_digest"] != base["manifest_digest"]
    assert later["replay"]["reused"] == 1 and later["results"] == rebuilt["results"]


def test_manifest_last_failed_write_is_invisible_and_retryable(tmp_path, monkeypatch):
    spec = ReplaySpec(FIXTURE_COHORT, (10,), (NO_AGE_LIMIT,), arrival_cutoff=3)
    inputs = CohortInput(FIXTURE_COHORT, (fixture_history("fixture"),))
    store = CohortStore(tmp_path)
    original_replace = records.os.replace

    def fail_manifest(source, destination):
        if destination.parent.name == "cohort_generations":
            raise OSError("simulated manifest publish failure")
        original_replace(source, destination)

    with monkeypatch.context() as patch:
        patch.setattr(records.os, "replace", fail_manifest)
        with pytest.raises(OSError, match="publish failure"):
            store.run(spec, inputs)
    assert len(list((tmp_path / "cohort_results").glob("*.json"))) == 1
    assert not list(tmp_path.rglob("*.part"))
    assert store.list_generations(FIXTURE_COHORT) == []
    key = cohort.generation_identity(digest(inputs.manifest()), spec.payload())
    with pytest.raises(FileNotFoundError):
        store.get_generation(key)
    assert CohortStore(tmp_path).run(spec, inputs)["generation_id"] == key
    assert len(store.list_generations(FIXTURE_COHORT)) == 1


def test_incomplete_batch_cannot_publish(tmp_path, monkeypatch):
    spec = ReplaySpec(FIXTURE_COHORT, (10,), (NO_AGE_LIMIT,), arrival_cutoff=3)
    inputs = CohortInput(FIXTURE_COHORT, (fixture_history("a"), fixture_history("b")))
    batch = replay_batch(spec, inputs.histories[:1])
    monkeypatch.setattr(cohort, "replay_batch", lambda *_: batch)
    store = CohortStore(tmp_path)
    with pytest.raises(records.RecordError, match="expected roster"):
        store.run(spec, inputs)
    assert store.list_generations(FIXTURE_COHORT) == []


def test_batch_partitioning_and_digest_validation(tmp_path, monkeypatch):
    spec = ReplaySpec(FIXTURE_COHORT, (10, 20), (NO_AGE_LIMIT, MAX_180_DAYS), arrival_cutoff=3)
    inputs = CohortInput(FIXTURE_COHORT, (fixture_history("a"), fixture_history("b"), fixture_history("c")))
    whole = replay_batch(spec, inputs.histories)
    first = replay_batch(spec, inputs.histories[1:])
    last = replay_batch(spec, inputs.histories[:1])
    merged = cohort.assemble_results(spec, inputs.manifest(), [*first["patient_results"], *last["patient_results"]])
    assert digest(merged["patients"]) == whole["output_digest"]
    assert merged["summary"] == summarize(spec, whole["patient_results"])
    monkeypatch.setattr(cohort, "replay_batch", lambda *_: {**whole, "batch_input_digest": "wrong"})
    store = CohortStore(tmp_path)
    with pytest.raises(records.RecordError, match="Batch scope"):
        store.run(spec, inputs)
    assert store.list_generations(FIXTURE_COHORT) == []
