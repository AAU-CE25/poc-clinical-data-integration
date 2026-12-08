from dataclasses import replace
import hashlib
import io
import tarfile

import pytest

from lakehouse_poc.vht_replay.observations import (
    CASE, DAY, FOLLOW_UP, LUAD, VALUE, Clock, DayStatus, Label, PatientHistory, PatientKey, ValueStatus,
    load_luad_archive, synthetic_history,
)
from lakehouse_poc.vht_replay.state import StateSelector, project, source_inventory


def test_frozen_roster_and_hand_checked_rows(luad, oracle):
    expected = oracle["real"]
    history = luad.histories[expected["patient_id"]]
    assert luad.archive_sha256 == oracle["archive_sha256"]
    assert len(luad.histories) == oracle["clinical_patients"]
    assert any(not item.observations for item in luad.histories.values())
    assert [[obs.source_ref.row, obs.raw_day, obs.raw_value, obs.source_ref.follow_up_id]
            for obs in history.observations] == expected["rows"]

    first = project(StateSelector.for_history(history, expected["issue_day"]), history)
    assert first.status_evidence.candidate_label == expected["output"]
    assert first.status_evidence.age_days == 0
    assert [row.source_ref.row for row in first.observations] == [1479]
    later = project(StateSelector.for_history(history, expected["stale_cutoff"]), history)
    assert later.status_evidence.latest_day == expected["issue_day"]
    assert later.status_evidence.age_days == expected["stale_age"]
    assert {row.source_ref.row for row in later.observations} == {1479, 1481}
    assert len(later.status_evidence.missing_ids) == 1
    target = project(StateSelector.for_history(history, expected["target_day"]), history)
    assert target.status_evidence.candidate_label == expected["target"]
    assert len(target.status_evidence.contributing_ids) == 2
    assert not target.status_evidence.conflict


def _archive(tmp_path):
    patient, empty = "TCGA-XX-0001", "TCGA-XX-0002"
    label = "TF-Tumor Free"
    lines = [
        (patient, "repeat", "10", label), (patient, "repeat", "10", label),
        (patient, "repeat", "10", "WT-With Tumor"), (patient, "late", "11", "'--"),
        (patient, "undated", "'--", label), (patient, "negative", "-3", label),
        (patient, "unparseable", "1.5", label), (patient, "unknown", "8", "Unmapped"),
        ("TCGA-XX-0003", "unlinked", "10", label), ("'--", "blank-key", "10", label),
    ]
    path = tmp_path / "small.tar.gz"
    with tarfile.open(path, "w:gz") as archive:
        tables = {"clinical.tsv": f"{CASE}\n{patient}\n{empty}\n",
                  "follow_up.tsv": "\n".join("\t".join(row) for row in [(CASE, FOLLOW_UP, DAY, VALUE), *lines])}
        for name, table in tables.items():
            payload = table.encode()
            info = tarfile.TarInfo(name)
            info.size = len(payload)
            archive.addfile(info, io.BytesIO(payload))
    return path, patient, hashlib.sha256(path.read_bytes()).hexdigest()


def test_import_quarantines_unlinked_rows_and_preserves_conflicts(tmp_path):
    path, patient, sha = _archive(tmp_path)
    with pytest.raises(ValueError, match="SHA-256"):
        load_luad_archive(path)
    dataset = load_luad_archive(path, expected_sha256=sha)
    assert [row.follow_up_id for row in dataset.quarantined] == ["unlinked", "blank-key"]
    assert dataset.manifest()["quarantined_rows"] == 2
    history = dataset.histories[patient]
    selector = StateSelector.for_history(history, 11)
    state = project(selector, history)
    assert state.status_evidence.latest_day == 10
    assert state.status_evidence.conflict and state.status_evidence.candidate_label is None
    assert len(set(state.status_evidence.contributing_ids)) == 3
    assert len(state.status_evidence.incompatible_ids) == len(state.status_evidence.missing_ids) == 1
    inventory = source_inventory(history, selector)
    assert {obs.day_status for obs in inventory} == {DayStatus.MISSING, DayStatus.NEGATIVE, DayStatus.INVALID}
    assert all(obs.value_status == ValueStatus.KNOWN and obs.day is None for obs in inventory)


def test_patient_revision_independent_of_order_and_global_source_location(luad):
    history = luad.histories["TCGA-05-5420"]
    moved = tuple(replace(obs, source_ref=replace(obs.source_ref, row=obs.source_ref.row + 8, archive_sha256="moved"))
                  for obs in reversed(history.observations))
    reordered = replace(history, source_digest="moved", observations=moved)
    assert reordered.revision == history.revision
    selector = StateSelector.for_history(history, 457)
    assert project(selector, reordered).state_id == project(selector, history).state_id
    assert project(selector, reordered).source_digest == "moved"


def test_fixture_cutoff_late_arrival_revision_and_duplicate(oracle):
    history = synthetic_history()
    expected = oracle["synthetic"]
    assert history.patient_key.patient_id == expected["patient_id"]
    assert history.clock == Clock.SIMULATED

    def at(day, arrival):
        return project(StateSelector.for_history(history, day, arrival), history)

    initial = at(expected["issue_day"], expected["issue_arrival"])
    assert [(row.day, row.normalized_value) for row in initial.observations] == [(10, Label.TUMOR_FREE)]
    assert not at(5, 1).observations
    assert at(5, expected["late_arrival"]).status_evidence.candidate_label == Label.WITH_TUMOR
    assert at(20, 3).status_evidence.candidate_label == expected["first_target"]
    assert at(20, 4).status_evidence.candidate_label == expected["corrected_target"]
    assert at(20, 3).status_evidence.contributing_ids != at(20, 4).status_evidence.contributing_ids
    conflict = at(expected["conflict_day"], expected["conflict_arrival"])
    assert conflict.status_evidence.conflict
    assert len(conflict.observations) == expected["active_rows_after_duplicate"]
    assert replace(history, deliveries=(*history.deliveries, history.deliveries[-1])).revision == history.revision
    prior_revision = replace(history, deliveries=history.deliveries[:3])
    assert prior_revision.source_digest != history.source_digest
    assert prior_revision.visible_observations(3) == history.visible_observations(3)


def test_fixture_rejects_bad_delivery_and_patient_or_clock_mismatch():
    history = synthetic_history()
    original, corrected = history.deliveries[:1], history.deliveries[3]
    with pytest.raises(ValueError, match="active evidence"):
        replace(history, deliveries=(*original, corrected))
    with pytest.raises(ValueError, match="different payload"):
        replace(history, deliveries=(*original, replace(original[0], sequence=9)))
    with pytest.raises(ValueError, match="increasing"):
        replace(history, deliveries=(history.deliveries[1], history.deliveries[0]))
    with pytest.raises(ValueError, match="different patient"):
        other_observation = replace(original[0].observation, patient_key=PatientKey(LUAD, "TCGA-XX-0001"))
        replace(history, deliveries=(replace(original[0], observation=other_observation),))
    selector = StateSelector.for_history(history, 10, 1)
    with pytest.raises(ValueError, match="revision and clock"):
        project(replace(selector, patient_revision="different"), history)
    with pytest.raises(ValueError, match="revision and clock"):
        project(replace(selector, clock_mode=Clock.RECORDED, arrival_cutoff=None), history)
    with pytest.raises(ValueError, match="simulated arrivals"):
        replace(selector, arrival_cutoff=None)
    with pytest.raises(ValueError, match="another patient"):
        PatientHistory(PatientKey(LUAD, "TCGA-XX-0001"), "source", (original[0].observation,))
