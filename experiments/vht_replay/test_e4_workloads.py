"""E4 input provenance, rekeying, and integration with the unchanged coordinator."""

from dataclasses import asdict

import pytest

from e4_workloads import build_base, build_target, validate_result_references
from lakehouse_poc.vht_replay.cohort import CohortInput, Operation, ReplaySpec
from lakehouse_poc.vht_replay.coordinator import Coordinator
from lakehouse_poc.vht_replay.execution import MAX_180_DAYS, NO_AGE_LIMIT
from lakehouse_poc.vht_replay.identity import canonical_json, digest
from lakehouse_poc.vht_replay.observations import ARCHIVE_SHA256, LUAD, LuadImport


@pytest.fixture(scope="module")
def native():
    return build_base(1)


def test_native_revisions_have_exact_nested_counts_and_do_not_mutate_archive(native):
    original_digest = digest(native.manifest())
    assert native.luad_import.archive_sha256 == ARCHIVE_SHA256
    last_set = set()
    for pct, expected in ((1, 6), (10, 59), (100, 585)):
        target, record = build_target(native, pct)
        assert record["base_manifest_digest"] == original_digest
        assert record["target_manifest_digest"] == digest(target.manifest())
        assert record["target_source_id"] == target.luad_import.archive_sha256 != ARCHIVE_SHA256
        assert record["target_bytes"] == len(canonical_json([asdict(h) for h in target.histories]).encode("utf-8"))
        changes = {a.patient_key.patient_id for a, b in zip(native.histories, target.histories, strict=True)
                   if a.revision != b.revision}
        assert changes == set(record["affected_ids"])
        assert last_set < changes and len(changes) == expected
        assert record["target_observations"] == 2703 + expected
        last_set = changes
    assert digest(native.manifest()) == original_digest
    with pytest.raises(ValueError):
        build_target(target, 1)


def test_rekeying_preserves_each_copy_and_all_support_is_patient_local(native):
    base = build_base(10)
    assert len(base.histories) == 5850
    assert base.luad_import.archive_sha256 != ARCHIVE_SHA256
    old_ids = {o.observation_id for h in native.histories for o in h.observations}
    new_ids = {o.observation_id for h in base.histories for o in h.observations}
    assert len(new_ids) == 27030 and new_ids.isdisjoint(old_ids)
    assert len({o.source_ref.follow_up_id for h in base.histories for o in h.observations}) == 27030
    for i, replica in enumerate(base.histories):
        original = native.histories[i % 585]
        assert replica.patient_key != original.patient_key
        assert [(o.raw_day, o.raw_value) for o in replica.observations] == [
            (o.raw_day, o.raw_value) for o in original.observations]
    target, manifest = build_target(base, 1)
    assert manifest["changed_count"] == 59 and manifest["target_observations"] == 27089
    assert manifest["base_kind"] == "synthetic_engineering_replicas"
    assert all(pid.startswith("E4-") for pid in manifest["affected_ids"])


def test_deterministic_target_survives_reload_and_selective_replay(tmp_path, native):
    target, record = build_target(native, 1)
    assert record == build_target(native, 1, 5420)[1]
    changed = set(record["affected_ids"])
    sample = changed | {"TCGA-05-5420", next(h.patient_key.patient_id for h in native.histories
                                             if not h.observations and h.patient_key.patient_id not in changed)}

    def subset(inputs):
        imported = inputs.luad_import
        return CohortInput.from_luad(LuadImport(imported.archive_sha256,
                                                {pid: imported.histories[pid] for pid in sample}, ()))

    # Isolated roots: no coalescing a previous generation, even for equal IDs.
    spec = ReplaySpec(LUAD, (180, 365), (NO_AGE_LIMIT, MAX_180_DAYS), Operation.EVALUATE)

    def run(root, inputs, parent=None):
        job = Coordinator(root).submit(spec, inputs, base_generation_id=parent)
        assert Coordinator(root).run_next()["status"] == "complete"
        return Coordinator(root).get_generation(job["generation_id"])

    initial = run(tmp_path / "reuse", subset(native))
    selective = run(tmp_path / "reuse", subset(target), initial["generation_id"])
    full = run(tmp_path / "full", subset(target))
    assert selective["generation_id"] == full["generation_id"]
    assert selective["replay"]["processed"] == len(changed)
    assert selective["replay"]["reused"] == len(sample - changed) > 0
    assert selective["results"] == full["results"]
    validate_result_references(subset(target), full["results"])
    comparison = next(row["comparison"] for p in full["results"]["patients"] for row in p["rows"]
                      if row["comparison"] and row["comparison"]["target_observation_ids"])
    comparison["target_observation_ids"] = ["0" * 64]
    with pytest.raises(ValueError, match="target references"):
        validate_result_references(subset(target), full["results"])
